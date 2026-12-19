from app.repository import Repository
from app.stream import FeatureHandler,KafkaPublisher,consume
from app.config import EVENTS
if __name__=='__main__':
    consume(EVENTS,'music-feature-v1',FeatureHandler(Repository(),KafkaPublisher()))
