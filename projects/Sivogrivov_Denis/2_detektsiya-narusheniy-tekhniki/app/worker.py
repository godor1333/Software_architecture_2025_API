import os,json,logging
from .infra import producer,publish,retry,PgRepository,EvidenceStore,BROKER
from .core import Pipeline
from .vision import detector
logging.basicConfig(level=logging.INFO)
def main():
    from kafka import KafkaConsumer,TopicPartition,OffsetAndMetadata
    role=os.getenv('ROLE','detect'); p=retry(producer); repo=PgRepository(); store=EvidenceStore() if role=='incident' else None
    if role=='detect':
        pipeline=Pipeline(detector(),[lambda r:publish(p,'safety.detections',r)]); handler=pipeline.process; topic='safety.frames'
    else:
        def handler(r): store.save(r); repo.save(r)
        topic='safety.detections'
    consumer=KafkaConsumer(topic,bootstrap_servers=BROKER,group_id='safety-'+role,enable_auto_commit=False,auto_offset_reset='earliest',max_poll_records=1,max_poll_interval_ms=300000)
    for msg in consumer:
        try:
            r=json.loads(msg.value); retry(lambda:handler(r))
        except Exception as e:
            logging.exception('processing failed'); retry(lambda:publish(p,'safety.dlq',{'camera':'error','topic':topic,'offset':msg.offset,'partition':msg.partition,'error':str(e)[:500],'original':msg.value.decode(errors='replace')}))
        # Explicit one-record offset; failed DLQ write exits before commit.
        try: offset=OffsetAndMetadata(msg.offset+1,'',-1)
        except TypeError: offset=OffsetAndMetadata(msg.offset+1,'')
        consumer.commit({TopicPartition(msg.topic,msg.partition):offset})
if __name__=='__main__': main()
