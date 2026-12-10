from abc import ABC, abstractmethod
from typing import List, Optional, Set
from config import settings
from models import ClaimDecision, ClaimEvaluationResult, GraphFeatures, InsuranceClaimEvent
from patterns.strategy import IScoringStrategy


class ClaimContext:
    """Контекст заявки, проходящий через цепочку обработчиков."""

    def __init__(self, event: InsuranceClaimEvent, graph_features: GraphFeatures, known_claim_ids: Set[str]):
        self.event = event
        self.graph_features = graph_features
        self.known_claim_ids = known_claim_ids
        self.matched_rules: List[str] = []
        self.is_terminal: bool = False
        self.result: Optional[ClaimEvaluationResult] = None


class AbstractClaimHandler(ABC):
    """Паттерн Chain of Responsibility: базовый обработчик страховой заявки."""

    def __init__(self) -> None:
        self._next: Optional[AbstractClaimHandler] = None

    def set_next(self, handler: "AbstractClaimHandler") -> "AbstractClaimHandler":
        self._next = handler
        return handler

    def handle(self, context: ClaimContext) -> Optional[ClaimEvaluationResult]:
        self.process(context)
        if context.is_terminal and context.result is not None:
            return context.result
        if self._next is not None:
            return self._next.handle(context)
        return context.result

    @abstractmethod
    def process(self, context: ClaimContext) -> None:
        pass


class DuplicateClaimHandler(AbstractClaimHandler):
    """1. Отсечение повторной подачи заявки с тем же идентификатором."""

    def process(self, context: ClaimContext) -> None:
        if context.event.claim_id in context.known_claim_ids:
            context.matched_rules.append("RULE_DUPLICATE_CLAIM_ID")
            context.is_terminal = True
            context.result = ClaimEvaluationResult(
                claim_id=context.event.claim_id,
                policy_id=context.event.policy_id,
                client_id=context.event.client_id,
                is_fraud=True,
                fraud_score=1.0,
                decision=ClaimDecision.REJECTED_FRAUD,
                primary_reason="Обнаружена повторная подача заявки с дублирующимся claim_id",
                matched_rules=context.matched_rules,
                graph_features=context.graph_features,
            )


class PolicyLimitHandler(AbstractClaimHandler):
    """2. Проверка превышения страхового лимита полиса."""

    def process(self, context: ClaimContext) -> None:
        ev = context.event
        if ev.claim_amount_rub > ev.policy_coverage_rub * 1.1:
            context.matched_rules.append("RULE_EXCEEDS_POLICY_COVERAGE")
            context.is_terminal = True
            context.result = ClaimEvaluationResult(
                claim_id=ev.claim_id,
                policy_id=ev.policy_id,
                client_id=ev.client_id,
                is_fraud=True,
                fraud_score=0.96,
                decision=ClaimDecision.REJECTED_FRAUD,
                primary_reason="Заявленная сумма превышает страховую сумму полиса более чем на 10%",
                matched_rules=context.matched_rules,
                graph_features=context.graph_features,
            )


class FraudRingGraphHandler(AbstractClaimHandler):
    """3. Графовая проверка организованных мошеннических групп (NetworkX)."""

    def process(self, context: ClaimContext) -> None:
        gf = context.graph_features
        if gf.prior_fraud_neighbors >= 2 or gf.connected_component_size >= settings.graph_ring_size_threshold and gf.shared_bank_or_phone_links >= 2:
            context.matched_rules.append("RULE_FRAUD_RING_DETECTED")
            context.is_terminal = True
            context.result = ClaimEvaluationResult(
                claim_id=context.event.claim_id,
                policy_id=context.event.policy_id,
                client_id=context.event.client_id,
                is_fraud=True,
                fraud_score=0.93,
                decision=ClaimDecision.REJECTED_FRAUD,
                primary_reason=(
                    f"Выявлена связь с мошеннической сетью (компонента={gf.connected_component_size}, "
                    f"фрод-соседей={gf.prior_fraud_neighbors})"
                ),
                matched_rules=context.matched_rules,
                graph_features=gf,
            )


class ScoringStrategyHandler(AbstractClaimHandler):
    """4. Завершающий обработчик: вызов выбранной стратегии скоринга."""

    def __init__(self, strategy: IScoringStrategy) -> None:
        super().__init__()
        self.strategy = strategy

    def process(self, context: ClaimContext) -> None:
        context.result = self.strategy.evaluate(context)
        context.is_terminal = True
