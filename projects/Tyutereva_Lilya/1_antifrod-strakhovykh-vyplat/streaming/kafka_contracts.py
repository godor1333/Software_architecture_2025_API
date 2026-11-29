from dataclasses import dataclass
from typing import List
from config import settings


@dataclass(frozen=True)
class KafkaTopicSpec:
    name: str
    partitions: int
    replication_factor: int
    retention_days: int
    consumer_group: str
    description: str


TOPIC_SPECS: List[KafkaTopicSpec] = [
    KafkaTopicSpec(
        name=settings.kafka_topic_raw,
        partitions=8,
        replication_factor=3,
        retention_days=14,
        consumer_group="insurance-graph-enrichment-workers",
        description="Входящие страховые заявки из клиентских порталов и CRM",
    ),
    KafkaTopicSpec(
        name=settings.kafka_topic_enriched,
        partitions=8,
        replication_factor=3,
        retention_days=14,
        consumer_group="insurance-ml-scoring-workers",
        description="Заявки, обогащенные графовыми признаками NetworkX",
    ),
    KafkaTopicSpec(
        name=settings.kafka_topic_alerts,
        partitions=4,
        replication_factor=3,
        retention_days=90,
        consumer_group="siu-investigator-notifier",
        description="Высокорисковые заявки и мошеннические кольца для СИБ",
    ),
    KafkaTopicSpec(
        name=settings.kafka_topic_dlq,
        partitions=2,
        replication_factor=3,
        retention_days=30,
        consumer_group="claims-dlq-reprocessor",
        description="Dead Letter Queue для битых событий и сбоев схемы",
    ),
]
