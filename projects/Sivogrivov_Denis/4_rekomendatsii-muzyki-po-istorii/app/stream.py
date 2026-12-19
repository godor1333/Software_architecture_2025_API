import json, time, logging
from app.config import KAFKA, EVENTS, FEATURES, DLQ
from app.schemas import ListeningEvent
logger=logging.getLogger(__name__)

class KafkaPublisher:
    def __init__(self):
        from confluent_kafka import Producer
        self.producer=Producer({'bootstrap.servers':KAFKA,'enable.idempotence':True,'message.timeout.ms':5000,'acks':'all'})
    def publish(self,topic,key,payload):
        errors=[]
        self.producer.produce(topic,key=str(key),value=json.dumps(payload,ensure_ascii=False),on_delivery=lambda err,msg: errors.append(err) if err else None)
        if self.producer.flush(6) or errors: raise RuntimeError('Kafka delivery failed')

class FeatureHandler:
    def __init__(self,repository,publisher):
        self.repository=repository; self.publisher=publisher
    def __call__(self,payload):
        event=ListeningEvent.model_validate(payload)
        self.repository.record(event)
        # Re-publish even on replay: DB transaction may have finished before Kafka ack.
        self.publisher.publish(FEATURES,event.user_id,{'event_id':str(event.event_id),'user_id':event.user_id,'track_id':event.track_id})

def process_message(raw,handler,publisher,topic, key, sleep=time.sleep):
    try:
        payload=json.loads(raw)
    except (ValueError,TypeError):
        publisher.publish(DLQ,key,{'source':topic,'reason':'invalid JSON','raw':str(raw)[:2000]})
        return
    err=None
    for attempt in range(3):
        try:
            handler(payload); return
        except ValueError as exc:
            err=exc; break
        except Exception as exc:
            err=exc
            if attempt<2: sleep(2**attempt)
    publisher.publish(DLQ,key,{'source':topic,'reason':str(err)[:300],'payload':payload})

def consume(topic,group,handler):
    from confluent_kafka import Consumer
    consumer=Consumer({'bootstrap.servers':KAFKA,'group.id':group,'auto.offset.reset':'earliest','enable.auto.commit':False,'max.poll.interval.ms':300000})
    publisher=KafkaPublisher()
    consumer.subscribe([topic])
    try:
        while True:
            msg=consumer.poll(1)
            if msg is None: continue
            if msg.error(): logger.warning('%s',msg.error()); continue
            try:
                process_message(msg.value(),handler,publisher,topic,msg.key() or 'unknown')
                consumer.commit(message=msg,asynchronous=False)
            except Exception:
                # Exit instead of committing or advancing to next message.
                logger.exception('Processing or DLQ failed; consumer restarts')
                raise
    finally:
        consumer.close()
