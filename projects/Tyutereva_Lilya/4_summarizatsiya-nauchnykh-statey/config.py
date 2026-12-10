import os
from pydantic import BaseModel


class Settings(BaseModel):
    app_name: str = "Scientific Papers Ingestion & Summarization Service"
    app_version: str = "1.0.0"
    environment: str = os.getenv("ENVIRONMENT", "development")

    host: str = os.getenv("API_HOST", "0.0.0.0")
    port: int = int(os.getenv("API_PORT", "8003"))

    # Deduplication & Summarization
    near_duplicate_threshold: float = 0.80
    summary_sentences_per_section: int = 2

    # Kafka
    kafka_bootstrap_servers: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    kafka_topic_raw: str = "papers.raw"
    kafka_topic_dedup: str = "papers.deduplicated"
    kafka_topic_summarized: str = "papers.summarized"
    kafka_topic_dlq: str = "papers.dlq"

    # Elasticsearch & PostgreSQL
    elasticsearch_url: str = os.getenv("ELASTICSEARCH_URL", "http://localhost:9200")
    elasticsearch_index: str = "scientific_papers"
    postgres_dsn: str = os.getenv("POSTGRES_DSN", "postgresql://papers:papers@localhost:5432/papers_db")


settings = Settings()
