import json, time, logging, os, sqlite3
from datetime import timezone
from contextlib import contextmanager, closing
from threading import Lock
from app.model import Reading, analyze

RAW='city.readings.v1'
ALERT='city.alerts.v1'
DLQ='city.dlq.v1'
BROKER=os.getenv('BROKER','kafka:9092')

class Repository:
    def __init__(self,path=None):
        self.path=path
        if path:
            with self.connection() as c:
                c.execute('CREATE TABLE IF NOT EXISTS readings(ts TEXT,event_id TEXT,sensor TEXT,temperature REAL, noise REAL, pm25 REAL, humidity REAL,score REAL,anomaly INTEGER,factor TEXT,deviation REAL,PRIMARY KEY(ts,event_id))')
    @contextmanager
    def connection(self):
        if self.path:
            c=sqlite3.connect(self.path,timeout=4)
            c.row_factory=sqlite3.Row
        else:
            import psycopg
            from psycopg.rows import dict_row
            c=psycopg.connect(os.environ['DATABASE_URL'],row_factory=dict_row,
                              connect_timeout=3,options='-c statement_timeout=5000')
        with closing(c),c:
            yield c
    def save(self,row):
        keys=list(row)
        params=','.join(['?' if self.path else '%s']*len(keys))
        sql=f"INSERT INTO readings ({','.join(keys)}) VALUES ({params}) ON CONFLICT(ts,event_id) DO NOTHING"
        with self.connection() as c:
            c.execute(sql,list(row.values()))
            mark='?' if self.path else '%s'
            data=dict(c.execute(f'SELECT * FROM readings WHERE ts={mark} AND event_id={mark}',
                        (row['ts'],row['event_id'])).fetchone())
            if any(row[k]!=data[k] for k in ('sensor','temperature','noise','pm25','humidity')):
                raise ValueError('conflicting payload')
            data['ts']=row['ts']
            data['anomaly']=bool(data['anomaly'])
            return data
    def recent(self,limit=50,alerts=False,sensor=None,event_id=None):
        mark='?' if self.path else '%s'
        where=['anomaly'] if alerts else ['1=1']
        args=[]
        for key,val in [('sensor',sensor),('event_id',event_id)]:
            if val:
                where.append(key+'='+mark)
                args.append(val)
        sql='SELECT * FROM readings WHERE '+' AND '.join(where)+' ORDER BY ts DESC,event_id LIMIT '+mark
        with self.connection() as c:
            return [dict(dict(r),anomaly=bool(r['anomaly'])) for r in c.execute(sql,args+[limit]).fetchall()]
    def stats(self):
        with self.connection() as c:
            return dict(c.execute('SELECT count(*) AS total,count(DISTINCT sensor) AS stations,count(*) FILTER (WHERE anomaly) AS alerts FROM readings').fetchone())

class Breaker:
    def __init__(self,clock=time.monotonic):
        self.clock=clock
        self.lock=Lock()
        self.failures=0
        self.until=0
    def call(self,fn):
        with self.lock:
            if self.clock()<self.until:
                raise RuntimeError('circuit open')
            try:
                value=fn()
            except Exception:
                self.failures+=1
                if self.failures>=3:
                    self.until=self.clock()+15
                raise
            self.failures=0
            self.until=0
            return value

class Pipeline:
    def __init__(self,repo,method,observers):
        self.repo,self.method,self.observers=repo,method,observers
    def run(self,payload):
        event=Reading.model_validate(payload)
        data=event.model_dump(mode='json')
        data['ts']=event.ts.astimezone(timezone.utc).isoformat(timespec='microseconds')
        row=self.repo.save({**data,**analyze(event,self.method)})
        if row['anomaly']:
            for observer in self.observers:
                observer(row)
        return row

class Publisher:
    def __init__(self):
        from confluent_kafka import Producer
        self.client=Producer({'bootstrap.servers':BROKER,'enable.idempotence':True,
                              'message.timeout.ms':5000,'acks':'all'})
    def send(self,topic,key,payload):
        errors=[]
        self.client.produce(topic,key=key,value=json.dumps(payload,allow_nan=False),
            on_delivery=lambda err,msg: errors.append(err) if err else None)
        if self.client.flush(6) or errors:
            raise RuntimeError('Kafka delivery failed')

def handle(raw,pipeline,publisher,sleep=time.sleep):
    for attempt in range(3):
        try:
            return pipeline.run(json.loads(raw))
        except ValueError as exc:
            reason=str(exc)
            break
        except Exception as exc:
            reason=type(exc).__name__
            if attempt<2:
                sleep(2**attempt)
    publisher.send(DLQ,'failed',dict(source=RAW,error=reason[:400],raw=str(raw)[:2000]))

def consume():
    from confluent_kafka import Consumer
    from app.model import Hybrid
    pub=Publisher()
    pipeline=Pipeline(Repository(),Hybrid(),[
        lambda r: pub.send(ALERT,r['sensor'],r),
        lambda r: logging.warning('ALERT %s',r)])
    consumer=Consumer({'bootstrap.servers':BROKER,'group.id':'city-detector-v1',
        'auto.offset.reset':'earliest','enable.auto.commit':False})
    consumer.subscribe([RAW])
    try:
        while True:
            msg=consumer.poll(1)
            if msg is None: continue
            if msg.error():
                logging.warning('%s',msg.error())
                continue
            handle(msg.value(),pipeline,pub)
            consumer.commit(message=msg,asynchronous=False)
    finally:
        consumer.close()

if __name__=='__main__':
    consume()
