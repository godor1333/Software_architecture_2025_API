import os,json,io,base64,time
from .core import CircuitBreaker
BROKER=os.getenv('KAFKA_BOOTSTRAP','kafka:9092'); DSN=os.getenv('PG_DSN','postgresql://safety:demo_password@postgres:5432/safety'); BUCKET='evidence'
class MemoryRepository:
    def __init__(self): self.frames={}; self.objects={}
    def save(self,r): self.frames.setdefault(r['frame_id'],r)
    def list(self,limit=100): return [dict(frame_id=r['frame_id'],camera=r['camera'],ts=r['ts'],inference_ms=r['inference_ms'],incidents=r['incidents']) for r in list(self.frames.values())[-limit:][::-1]]
    def stats(self):
        all_i=[i for r in self.frames.values() for i in r['incidents']]; return {'frames':len(self.frames),'incidents':len(all_i),'by_kind':{k:sum(i['kind']==k for i in all_i) for k in ('NO_HELMET','NO_VEST','DANGER_ZONE')}}
    def evidence(self,fid): return base64.b64decode(self.frames[fid]['evidence'])
class PgRepository:
    def conn(self):
        import psycopg
        return psycopg.connect(DSN,connect_timeout=5,options='-c statement_timeout=5000')
    def save(self,r):
        with self.conn() as c:
            c.execute('INSERT INTO frames VALUES (%s,%s,to_timestamp(%s),%s,%s::jsonb) ON CONFLICT DO NOTHING',(r['frame_id'],r['camera'],r['ts'],r['inference_ms'],json.dumps(r['boxes'])))
            for i in r['incidents']: c.execute('INSERT INTO incidents VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING',(i['id'],r['frame_id'],i['kind'],i['person_index']))
    def list(self,limit=100):
        with self.conn() as c:
            rows=c.execute("SELECT f.id,f.camera,extract(epoch from f.ts),f.inference_ms,coalesce(jsonb_agg(jsonb_build_object('id',i.id,'kind',i.kind,'person_index',i.person_index)) FILTER (WHERE i.id IS NOT NULL),'[]'::jsonb) FROM frames f LEFT JOIN incidents i ON i.frame_id=f.id GROUP BY f.id ORDER BY f.ts DESC LIMIT %s",(limit,)).fetchall()
        return [dict(frame_id=str(a),camera=b,ts=float(t),inference_ms=m,incidents=i) for a,b,t,m,i in rows]
    def stats(self):
        with self.conn() as c:
            n=c.execute('SELECT count(*) FROM frames').fetchone()[0]; counts=dict(c.execute('SELECT kind,count(*) FROM incidents GROUP BY kind').fetchall())
        return {'frames':n,'incidents':sum(counts.values()),'by_kind':{k:counts.get(k,0) for k in ('NO_HELMET','NO_VEST','DANGER_ZONE')}}
class EvidenceStore:
    def __init__(self):
        from minio import Minio
        import urllib3
        self.client=Minio(os.getenv('MINIO_ENDPOINT','minio:9000'),access_key=os.getenv('MINIO_ROOT_USER','demoaccess'),secret_key=os.getenv('MINIO_ROOT_PASSWORD','demo_password'),secure=False,http_client=urllib3.PoolManager(timeout=urllib3.Timeout(connect=3,read=5),retries=False)); self.cb=CircuitBreaker()
    def save(self,r):
        def put():
            if not self.client.bucket_exists(BUCKET):
                try: self.client.make_bucket(BUCKET)
                except Exception:
                    if not self.client.bucket_exists(BUCKET): raise
            b=base64.b64decode(r['evidence']); self.client.put_object(BUCKET,r['frame_id']+'.jpg',io.BytesIO(b),len(b),content_type='image/jpeg')
        return self.cb.call(put)
    def evidence(self,fid):
        res=self.client.get_object(BUCKET,fid+'.jpg')
        try: return res.read()
        finally: res.close(); res.release_conn()
def producer():
    from kafka import KafkaProducer
    return KafkaProducer(bootstrap_servers=BROKER,acks='all',retries=3,max_block_ms=10000,request_timeout_ms=10000,value_serializer=lambda r:json.dumps(r,separators=(',',':')).encode(),key_serializer=lambda k:k.encode())
def publish(p,topic,r): p.send(topic,key=r.get('camera','unknown'),value=r).get(timeout=15)
def retry(fn,attempts=4):
    for i in range(attempts):
        try: return fn()
        except Exception:
            if i==attempts-1: raise
            time.sleep(2**i)
