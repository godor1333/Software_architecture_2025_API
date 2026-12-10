import os
from pydantic import BaseModel


class Settings(BaseModel):
    app_name: str = "Insurance Claims Antifraud Service"
    app_version: str = "1.0.0"
    environment: str = os.getenv("ENVIRONMENT", "development")

    host: str = os.getenv("API_HOST", "0.0.0.0")
    port: int = int(os.getenv("API_PORT", "8000"))

    # Kafka
    kafka_bootstrap_servers: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    kafka_topic_raw: str = "claims.raw"
    kafka_topic_enriched: str = "claims.graph_enriched"
    kafka_topic_alerts: str = "claims.fraud_alerts"
    kafka_topic_dlq: str = "claims.dlq"
    kafka_consumer_group: str = "insurance-antifraud-workers"

    # PostgreSQL & ClickHouse
    postgres_dsn: str = os.getenv("POSTGRES_DSN", "postgresql://antifraud:antifraud@localhost:5432/claims_db")
    clickhouse_host: str = os.getenv("CLICKHOUSE_HOST", "localhost")
    clickhouse_port: int = int(os.getenv("CLICKHOUSE_PORT", "8123"))
    clickhouse_db: str = os.getenv("CLICKHOUSE_DB", "insurance_analytics")

    # Thresholds
    fraud_threshold: float = 0.65
    suspicious_threshold: float = 0.40
    high_claim_ratio_threshold: float = 0.85
    early_claim_days_threshold: int = 14
    graph_ring_size_threshold: int = 4

    use_mock_fallbacks_if_offline: bool = True


settings = Settings()
