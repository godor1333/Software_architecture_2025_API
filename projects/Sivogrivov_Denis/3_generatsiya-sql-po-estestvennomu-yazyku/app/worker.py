import os,json,time,logging
from kafka import KafkaConsumer
from .infra import make_services,KafkaBus
from .core import QueryFacade,Rejected,Unavailable
logging.basicConfig(level=logging.INFO); log=logging.getLogger('worker')
def main():
    store,cache=make_services(); facade=QueryFacade(store,cache); bus=KafkaBus()
    consumer=KafkaConsumer('sql.requests.v1',bootstrap_servers=os.getenv('KAFKA_BOOTSTRAP','kafka:9092'),group_id='sql-workers-v1',auto_offset_reset='earliest',enable_auto_commit=False,max_poll_records=1,max_poll_interval_ms=900000)
    for message in consumer:
        id='unknown'; error=None
        try:
            payload=json.loads(message.value); id=payload['id']; job=store.get(id)
            if not job: raise ValueError('Unknown job')
        except (ValueError,KeyError,TypeError) as e:
            bus.send('sql.dlq.v1',id,{'v':1,'id':id,'error':'Invalid message'}); consumer.commit(); continue
        if job['status']=='PENDING':
            for attempt in range(2):
                try:
                    r=facade.run(job['question'],job['engine']); store.finish(id,'DONE',r); error=None; break
                except Rejected as e:
                    store.finish(id,'REJECTED',error=str(e)); error=None; break
                except Exception as e:
                    log.exception('Attempt %s failed',attempt+1); error='Technical failure'; time.sleep(2**attempt)
            if error: store.finish(id,'ERROR',error=error)
        final=store.get(id)
        if final['status']=='ERROR': bus.send('sql.dlq.v1',id,{'v':1,'id':id,'error':final['error']})
        bus.send('sql.results.v1',id,{'v':1,'id':id,'status':final['status']}); consumer.commit(); log.info('%s %s',id,final['status'])
if __name__=='__main__': main()
