import json, os
from app.core import Application, Decision, Conflict

class PostgresRepository:
    def __init__(self):
        import psycopg
        self.connect=lambda:psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=3,options='-c statement_timeout=5000')
    def get(self, application_id):
        with self.connect() as c:
            row=c.execute('SELECT payload, decision FROM decisions WHERE id=%s',(application_id,)).fetchone()
        return (Application(**row[0]),Decision(**row[1])) if row else None
    def save(self,a,d):
        from psycopg.types.json import Jsonb
        with self.connect() as c:
            c.execute('INSERT INTO decisions(id,payload,decision) VALUES (%s,%s,%s) ON CONFLICT (id) DO NOTHING',(a.application_id,Jsonb(a.model_dump(mode='json')),Jsonb(d.model_dump(mode='json'))))
            row=c.execute('SELECT payload,decision FROM decisions WHERE id=%s',(a.application_id,)).fetchone()
            if Application(**row[0])!=a: raise Conflict('application_id already used')
            return Decision(**row[1])
    def recent(self):
        with self.connect() as c: rows=c.execute('SELECT decision FROM decisions ORDER BY created_at DESC LIMIT 100').fetchall()
        return [Decision(**r[0]) for r in rows]

class RedisAdapter:
    def __init__(self):
        import redis
        self.client=redis.Redis.from_url(os.environ['REDIS_URL'],socket_timeout=1,socket_connect_timeout=1)
    def put(self,key,data): self.client.setex('features:'+key,3600,json.dumps(data))

class KafkaAdapter:
    def __init__(self):
        from confluent_kafka import Producer
        self.p=Producer({'bootstrap.servers':os.environ['KAFKA_BOOTSTRAP'],'enable.idempotence':True,'message.timeout.ms':5000})
    def send(self,topic,key,payload):
        errors=[]
        self.p.produce(topic,key=str(key),value=json.dumps(payload).encode(),on_delivery=lambda err,msg: errors.append(err) if err else None)
        if self.p.flush(6) or errors: raise RuntimeError('Kafka delivery not confirmed')

class ClickHouseAdapter:
    def __init__(self):
        import clickhouse_connect
        self.client=clickhouse_connect.get_client(host=os.getenv('CLICKHOUSE_HOST','clickhouse'),username='antifraud',password=os.environ['CLICKHOUSE_PASSWORD'],connect_timeout=3,send_receive_timeout=5)
    def write(self,d):
        self.client.insert('fraud_events',[[str(d.application_id),d.status,d.risk_score]],column_names=['id','status','risk_score'])
    def summary(self):
        rows=self.client.query('SELECT status,count() FROM (SELECT id,argMax(status,created_at) AS status FROM fraud_events GROUP BY id) GROUP BY status').result_rows
        return {r[0]:r[1] for r in rows}
