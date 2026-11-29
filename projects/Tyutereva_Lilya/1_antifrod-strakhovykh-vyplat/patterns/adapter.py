from abc import ABC, abstractmethod
from typing import Any, Dict, List
from models import ClaimEvaluationResult


class IStorageAdapter(ABC):
    """Паттерн Adapter: унифицированный интерфейс записи в внешние хранилища."""

    @abstractmethod
    def write_record(self, record: Dict[str, Any]) -> bool:
        pass


class ClickHouseAnalyticsAdapter(IStorageAdapter):
    """Адаптер для аналитической СУБД ClickHouse (с локальным буфером при offline-режиме)."""

    def __init__(self, host: str, port: int, database: str) -> None:
        self.host = host
        self.port = port
        self.database = database
        self.buffered_rows: List[Dict[str, Any]] = []

    def write_record(self, record: Dict[str, Any]) -> bool:
        self.buffered_rows.append(record)
        return True

    def from_result(self, res: ClaimEvaluationResult) -> Dict[str, Any]:
        return {
            "claim_id": res.claim_id,
            "policy_id": res.policy_id,
            "client_id": res.client_id,
            "fraud_score": res.fraud_score,
            "decision": res.decision.value,
            "graph_risk_score": res.graph_features.graph_risk_score,
            "processing_time_ms": res.processing_time_ms,
        }


class PostgreSQLClaimsAdapter(IStorageAdapter):
    """Адаптер транзакционного хранилища PostgreSQL для рабочих дел следователей СИБ."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self.cases_log: List[Dict[str, Any]] = []

    def write_record(self, record: Dict[str, Any]) -> bool:
        self.cases_log.append(record)
        return True


class KafkaTopicAdapter:
    """Адаптер публикации событий в брокер Apache Kafka (с локальным журналом в dev/test)."""

    def __init__(self, bootstrap_servers: str) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.published_events: List[Dict[str, Any]] = []

    def publish(self, topic: str, key: str, payload: Dict[str, Any]) -> None:
        self.published_events.append({"topic": topic, "key": key, "payload": payload})
