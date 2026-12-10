from abc import ABC, abstractmethod
import threading
from typing import Dict, List, Optional, Set
from models import (
    AntifraudServiceMetrics,
    ClaimDecision,
    ClaimEvaluationResult,
    InsuranceClaimEvent,
    InvestigatorAlert,
)


class IClaimRepository(ABC):
    """Паттерн Repository: абстракция хранилища заявок, вердиктов и алертов."""

    @abstractmethod
    def save_evaluation(self, event: InsuranceClaimEvent, result: ClaimEvaluationResult) -> None:
        pass

    @abstractmethod
    def get_known_claim_ids(self) -> Set[str]:
        pass

    @abstractmethod
    def get_claim(self, claim_id: str) -> Optional[ClaimEvaluationResult]:
        pass

    @abstractmethod
    def save_alert(self, alert: InvestigatorAlert) -> None:
        pass

    @abstractmethod
    def get_alerts(self, limit: int = 50) -> List[InvestigatorAlert]:
        pass

    @abstractmethod
    def get_metrics(self, graph_nodes: int, graph_edges: int) -> AntifraudServiceMetrics:
        pass


class InMemoryClaimRepository(IClaimRepository):
    """Потокобезопасный In-Memory репозиторий для локального запуска и unit/integration тестов."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._events: Dict[str, InsuranceClaimEvent] = {}
        self._results: Dict[str, ClaimEvaluationResult] = {}
        self._alerts: List[InvestigatorAlert] = []
        self._latencies_ms: List[float] = []

    def save_evaluation(self, event: InsuranceClaimEvent, result: ClaimEvaluationResult) -> None:
        with self._lock:
            self._events[event.claim_id] = event
            self._results[event.claim_id] = result
            self._latencies_ms.append(result.processing_time_ms)

    def get_known_claim_ids(self) -> Set[str]:
        with self._lock:
            return set(self._results.keys())

    def get_claim(self, claim_id: str) -> Optional[ClaimEvaluationResult]:
        with self._lock:
            return self._results.get(claim_id)

    def save_alert(self, alert: InvestigatorAlert) -> None:
        with self._lock:
            self._alerts.append(alert)

    def get_alerts(self, limit: int = 50) -> List[InvestigatorAlert]:
        with self._lock:
            return list(reversed(self._alerts[-limit:]))

    def get_metrics(self, graph_nodes: int, graph_edges: int) -> AntifraudServiceMetrics:
        with self._lock:
            total = len(self._results)
            rejected = sum(1 for r in self._results.values() if r.decision == ClaimDecision.REJECTED_FRAUD)
            review = sum(1 for r in self._results.values() if r.decision == ClaimDecision.MANUAL_REVIEW)
            fraud_rate = round((rejected / total * 100.0), 2) if total else 0.0
            avg_lat = round(sum(self._latencies_ms) / len(self._latencies_ms), 2) if self._latencies_ms else 0.0
            return AntifraudServiceMetrics(
                total_claims=total,
                rejected_fraud_count=rejected,
                manual_review_count=review,
                fraud_rate_percentage=fraud_rate,
                avg_latency_ms=avg_lat,
                graph_nodes_count=graph_nodes,
                graph_edges_count=graph_edges,
                alerts_generated=len(self._alerts),
            )
