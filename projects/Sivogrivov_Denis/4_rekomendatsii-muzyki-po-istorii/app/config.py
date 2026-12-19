import os
DB_URL=os.getenv('DATABASE_URL','postgresql://music:music@postgres:5432/music')
KAFKA=os.getenv('KAFKA_BOOTSTRAP','kafka:9092')
REDIS_URL=os.getenv('REDIS_URL','redis://redis:6379/0')
RECOMMENDER_URL=os.getenv('RECOMMENDER_URL','http://recommender:8001')
MODEL_BACKEND=os.getenv('MODEL_BACKEND','numpy')
EVENTS='music.listens.v1'
FEATURES='music.features.v1'
DLQ='music.dlq.v1'
