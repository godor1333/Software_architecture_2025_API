import os, json, sqlite3, threading
from contextlib import closing
from .data import generate
from .core import Validator
class LocalStore:
    def __init__(self):
        self.conn=sqlite3.connect(':memory:',check_same_thread=False); self.lock=threading.RLock(); self.jobs={}
        self.conn.execute('CREATE TABLE sales(id INTEGER,year INTEGER,month INTEGER,region TEXT,category TEXT,quantity INTEGER,revenue INTEGER)'); self.conn.executemany('INSERT INTO sales VALUES(?,?,?,?,?,?,?)',generate()); self.conn.commit(); self.conn.execute('PRAGMA query_only=ON')
    def query(self,sql):
        sql=Validator().validate(sql)
        with self.lock:
            cur=self.conn.execute(sql); return [d[0] for d in cur.description],[list(r) for r in cur.fetchall()]
    def submit(self,id,q,e):
        with self.lock:
            return self.jobs.setdefault(id,{'id':id,'question':q,'engine':e,'status':'PENDING','result':None,'error':None}) .copy()
    def get(self,id):
        with self.lock: return self.jobs[id].copy() if id in self.jobs else None
    def finish(self,id,status,result=None,error=None):
        with self.lock:
            if self.jobs[id]['status']=='PENDING': self.jobs[id].update(status=status,result=result,error=error)
    def recent(self):
        with self.lock: return [x.copy() for x in list(self.jobs.values())[::-1][:30]]
class PgStore:
    def __init__(self):
        import psycopg
        self.pg=psycopg; self.jobs_url=os.environ['JOBS_URL']; self.query_url=os.environ['QUERY_URL']
    def query(self,sql):
        sql=Validator().validate(sql)
        with self.pg.connect(self.query_url,connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute('SET TRANSACTION READ ONLY'); cur.execute("SET LOCAL statement_timeout = '3000ms'"); cur.execute("SET LOCAL lock_timeout = '1000ms'"); cur.execute(sql); return [d.name for d in cur.description],json.loads(json.dumps(cur.fetchall(),default=lambda x:float(x)))
    def _jobs(self,sql,args=(),many=False):
        from psycopg.rows import dict_row
        with self.pg.connect(self.jobs_url,connect_timeout=5,row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '5000ms'"); cur.execute(sql,args)
                if cur.description: return cur.fetchall() if many else cur.fetchone()
    def submit(self,id,q,e):
        self._jobs('INSERT INTO jobs(id,question,engine) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(id,q,e)); return self.get(id)
    def get(self,id): return self._jobs('SELECT id,question,engine,status,result,error FROM jobs WHERE id=%s',(id,))
    def finish(self,id,status,result=None,error=None):
        self._jobs('UPDATE jobs SET status=%s,result=%s::jsonb,error=%s WHERE id=%s AND status=\'PENDING\'',(status,json.dumps(result,ensure_ascii=False),error,id))
    def recent(self): return self._jobs('SELECT id,question,engine,status,result,error FROM jobs ORDER BY created_at DESC LIMIT 30',many=True)
class KafkaBus:
    def __init__(self):
        from kafka import KafkaProducer
        self.producer=KafkaProducer(bootstrap_servers=os.getenv('KAFKA_BOOTSTRAP','kafka:9092'),acks='all',retries=3,max_block_ms=10000,request_timeout_ms=10000,value_serializer=lambda x:json.dumps(x,ensure_ascii=False).encode(),key_serializer=lambda x:x.encode())
    def send(self,topic,id,payload): self.producer.send(topic,key=id,value=payload).get(timeout=15)
def make_services():
    if os.getenv('MODE','local')=='stream':
        import redis
        return PgStore(),redis.Redis.from_url(os.getenv('REDIS_URL','redis://redis:6379/0'),decode_responses=True,socket_timeout=1,socket_connect_timeout=1)
    return LocalStore(),None
