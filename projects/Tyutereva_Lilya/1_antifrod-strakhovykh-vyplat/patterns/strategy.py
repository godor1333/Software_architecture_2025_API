from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, List, Tuple
from config import settings
from models import ClaimDecision, ClaimEvaluationResult
from ml.feature_pipeline import ClaimFeaturePipeline
from ml.scorer import InsuranceModelScorer

if TYPE_CHECKING:
    from patterns.chain_of_responsibility import ClaimContext


class IScoringStrategy(ABC):
    """Паттерн Strategy: интерфейс алгоритма оценки риска страховой заявки."""

    @abstractmethod
    def evaluate(self, context: "ClaimContext") -> ClaimEvaluationResult:
        pass


class RuleBasedStrategy(IScoringStrategy):
    """Эвристическая стратегия оценки на базе бизнес-правил и графовых связей."""

    def evaluate(self, context: "ClaimContext") -> ClaimEvaluationResult:
        ev = context.event
        gf = context.graph_features
        score = 0.10
        reasons: List[str] = []
        rules = list(context.matched_rules)

        ratio = ev.claim_amount_rub / ev.policy_coverage_rub
        if ratio >= settings.high_claim_ratio_threshold:
            score += 0.30
            rules.append("RULE_HIGH_COVERAGE_RATIO")
            reasons.append("сумма выплаты близка к лимиту полиса")
        if ev.policy_age_days <= settings.early_claim_days_threshold:
            score += 0.25
            rules.append("RULE_EARLY_POLICY_CLAIM")
            reasons.append("заявка подана в первые 14 дней действия полиса")
        if not ev.has_police_report and ev.claim_amount_rub > 100_000:
            score += 0.20
            rules.append("RULE_NO_POLICE_REPORT")
            reasons.append("крупный ущерб без справки ГИБДД/полиции")
        if gf.graph_risk_score >= 0.35:
            score += 0.30
            rules.append("RULE_GRAPH_LINK_RISK")
            reasons.append("подозрительные связи в графе объектов/телефонов")

        score = round(min(1.0, score), 4)
        decision, is_fraud = _score_to_decision(score)
        reason_text = "; ".join(reasons) if reasons else "Заявка соответствует типовому профилю"

        return ClaimEvaluationResult(
            claim_id=ev.claim_id,
            policy_id=ev.policy_id,
            client_id=ev.client_id,
            is_fraud=is_fraud,
            fraud_score=score,
            decision=decision,
            primary_reason=reason_text,
            matched_rules=rules,
            graph_features=gf,
            features_used={},
        )


class MLOnlyStrategy(IScoringStrategy):
    """Чисто ML-стратегия на основе градиентного бустинга."""

    def __init__(self) -> None:
        self.pipeline = ClaimFeaturePipeline()
        self.scorer = InsuranceModelScorer()

    def evaluate(self, context: "ClaimContext") -> ClaimEvaluationResult:
        feats = self.pipeline.extract_dict(context.event, context.graph_features)
        score = self.scorer.predict_proba(feats)
        decision, is_fraud = _score_to_decision(score)
        reason = (
            f"ML-модель выявила высокий риск мошенничества (score={score:.2f})"
            if is_fraud
            else "ML-оценка в пределах нормы"
        )
        return ClaimEvaluationResult(
            claim_id=context.event.claim_id,
            policy_id=context.event.policy_id,
            client_id=context.event.client_id,
            is_fraud=is_fraud,
            fraud_score=score,
            decision=decision,
            primary_reason=reason,
            matched_rules=list(context.matched_rules),
            graph_features=context.graph_features,
            features_used=feats,
        )


class HybridGraphMLStrategy(IScoringStrategy):
    """Гибридная стратегия: объединяет градиентный бустинг, NetworkX-граф и доменные эвристики."""

    def __init__(self) -> None:
        self.pipeline = ClaimFeaturePipeline()
        self.scorer = InsuranceModelScorer()

    def evaluate(self, context: "ClaimContext") -> ClaimEvaluationResult:
        ev = context.event
        gf = context.graph_features
        feats = self.pipeline.extract_dict(ev, gf)
        ml_score = self.scorer.predict_proba(feats)

        rules = list(context.matched_rules)
        bonus = 0.0
        if gf.prior_fraud_neighbors > 0:
            bonus += 0.15
            rules.append("HYBRID_FRAUD_NEIGHBOR_BOOST")
        if ev.policy_age_days <= settings.early_claim_days_threshold and feats["claim_to_coverage_ratio"] > 0.75:
            bonus += 0.12
            rules.append("HYBRID_EARLY_HIGH_CLAIM")

        final_score = round(min(1.0, 0.75 * ml_score + 0.25 * gf.graph_risk_score + bonus), 4)
        decision, is_fraud = _score_to_decision(final_score)

        if decision == ClaimDecision.REJECTED_FRAUD:
            reason = f"Гибридный графовый+ML скор {final_score:.2f} превысил порог блокировки"
        elif decision == ClaimDecision.MANUAL_REVIEW:
            reason = f"Требуется проверка следователем СИБ (score={final_score:.2f})"
        else:
            reason = "Заявка одобрена к стандартному урегулированию"

        return ClaimEvaluationResult(
            claim_id=ev.claim_id,
            policy_id=ev.policy_id,
            client_id=ev.client_id,
            is_fraud=is_fraud,
            fraud_score=final_score,
            decision=decision,
            primary_reason=reason,
            matched_rules=rules,
            graph_features=gf,
            features_used=feats,
        )


def _score_to_decision(score: float) -> Tuple[ClaimDecision, bool]:
    if score >= settings.fraud_threshold:
        return ClaimDecision.REJECTED_FRAUD, True
    if score >= settings.suspicious_threshold:
        return ClaimDecision.MANUAL_REVIEW, False
    return ClaimDecision.APPROVED, False
