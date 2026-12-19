import os
from pydantic import BaseModel


class Settings(BaseModel):
    app_name: str = "Technical Documentation LLM RAG Assistant"
    app_version: str = "1.0.0"
    environment: str = os.getenv("ENVIRONMENT", "development")

    host: str = os.getenv("API_HOST", "0.0.0.0")
    port: int = int(os.getenv("API_PORT", "8002"))

    # RAG / Chunking / Embeddings
    embedding_dimension: int = 384
    chunk_size_words: int = 90
    chunk_overlap_words: int = 20
    min_relevance_score: float = 0.22

    # Vector DB (Qdrant / pgvector)
    qdrant_url: str = os.getenv("QDRANT_URL", "http://localhost:6333")
    qdrant_collection: str = "tech_docs_chunks"
    postgres_dsn: str = os.getenv("POSTGRES_DSN", "postgresql://rag:rag@localhost:5432/techdocs_pgvector")

    # Kafka & MinIO
    kafka_bootstrap_servers: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    kafka_topic_ingest: str = "docs.ingestion.raw"
    kafka_topic_indexed: str = "docs.indexed"
    kafka_topic_dlq: str = "docs.dlq"
    minio_endpoint: str = os.getenv("MINIO_ENDPOINT", "localhost:9000")
    minio_bucket: str = "tech-docs-raw"


settings = Settings()
