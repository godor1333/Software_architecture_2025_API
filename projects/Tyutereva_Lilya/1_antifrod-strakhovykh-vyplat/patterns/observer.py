from abc import ABC, abstractmethod
from typing import List
from config import settings
from models import ClaimDecision, ClaimEvaluationResult, InsuranceClaimEvent, InvestigatorAlert
from patterns.adapter import ClickHouseAnalyticsAdapter, KafkaTopicAdapter
from patterns.repository import IClaimRepository


class IClaimObserver(ABC):
    """Паттерн Observer: подписчик на события оценки страховых заявок."""

    @abstractmethod
    def on_claim_evaluated(self, event: InsuranceClaimEvent, result: ClaimEvaluationResult) -> None:
        pass


class SIUInvestigatorObserver(IClaimObserver):
    """Создает инцидент-алерт для отдела расследований (СИБ) при подозрении на фрод."""

    def __init__(self, repository: IClaimRepository, kafka_adapter: KafkaTopicAdapter) -> None:
        self.repository = repository
        self.kafka_adapter = kafka_adapter

    def on_claim_evaluated(self, event: InsuranceClaimEvent, result: ClaimEvaluationResult) -> None:
        if result.decision in (ClaimDecision.REJECTED_FRAUD, ClaimDecision.MANUAL_REVIEW):
            alert = InvestigatorAlert(
                claim_id=event.claim_id,
                client_id=event.client_id,
                object_id=event.object_id,
                fraud_score=result.fraud_score,
                decision=result.decision,
                reason=result.primary_reason,
                linked_entities=[
                    f"phone:{event.phone}",
                    f"bank:{event.bank_account}",
                    f"shop:{event.repair_shop_id}",
                ],
            )
            self.repository.save_alert(alert)
            self.kafka_adapter.publish(
                settings.kafka_topic_alerts,
                key=event.claim_id,
                payload=alert.model_dump(),
            )


class ClickHouseAuditObserver(IClaimObserver):
    """Отправляет телеметрию каждой проверенной заявки в ClickHouse."""

    def __init__(self, ch_adapter: ClickHouseAnalyticsAdapter) -> None:
        self.ch_adapter = ch_adapter

    def on_claim_evaluated(self, event: InsuranceClaimEvent, result: ClaimEvaluationResult) -> None:
        self.ch_adapter.write_record(self.ch_adapter.from_result(result))


class ClaimEventSubject:
    """Издатель событий завершения скоринга страховых заявок."""

    def __init__(self) -> None:
        self._observers: List[IClaimObserver] = []

    def attach(self, observer: IClaimObserver) -> None:
        self._observers.append(observer)

    def notify(self, event: InsuranceClaimEvent, result: ClaimEvaluationResult) -> None:
        for obs in self._observers:
            obs.on_claim_evaluated(event, result)
