import os, time, json, logging
from confluent_kafka import Consumer
from app.core import Application, Engine, FeatureService, Processor, Conflict
from app.infra import RedisAdapter, PostgresRepository, KafkaAdapter, ClickHouseAdapter
from pydantic import ValidationError
logging.basicConfig(level=logging.INFO)

def consume(topic,group,handle):
    c=Consumer({'bootstrap.servers':os.environ['KAFKA_BOOTSTRAP'],'group.id':group,'auto.offset.reset':'earliest','enable.auto.commit':False}); c.subscribe([topic]); p=KafkaAdapter()
    try:
        while True:
            m=c.poll(1)
            if m is None: continue
            if m.error(): logging.warning('%s',m.error()); continue
            for attempt in range(3):
                try:
                    handle(json.loads(m.value())); break
                except (Conflict,ValidationError,ValueError) as e:
                    p.send('loan.dlq.v1',m.key().decode() if m.key() else '',{'topic':topic,'partition':m.partition(),'offset':m.offset(),'error':type(e).__name__}); break
                except Exception as e:
                    logging.warning('attempt %s: %s',attempt+1,type(e).__name__)
                    if attempt==2:
                        # Infrastructure outage: exit without commit; Docker restarts.
                        raise
                    time.sleep(2**attempt)
            c.commit(message=m,asynchronous=False)
    finally: c.close()

def main():
    if os.getenv('ROLE')=='analytics':
        from app.core import Decision
        sink=ClickHouseAdapter(); consume('loan.decisions.v1','analytics-v1',lambda data:sink.write(Decision(**data)))
    else:
        processor=Processor(PostgresRepository(),Engine(feature_service=FeatureService(RedisAdapter()))); p=KafkaAdapter()
        def handle(data):
            d=processor.process(Application(**data)); p.send('loan.decisions.v1',d.application_id,d.model_dump(mode='json'))
        consume('loan.applications.v1','scoring-v1',handle)
if __name__=='__main__': main()
