import time
from typing import List
from fastapi import FastAPI, HTTPException, Query
from config import settings
from graph.fraud_network import FraudNetworkGraph
from models import (
    AntifraudServiceMetrics,
    BatchClaimsRequest,
    BatchClaimsResponse,
    ClaimDecision,
    ClaimEvaluationResult,
    InsuranceClaimEvent,
    InvestigatorAlert,
)
from patterns.adapter import ClickHouseAnalyticsAdapter, KafkaTopicAdapter, PostgreSQLClaimsAdapter
from patterns.chain_of_responsibility import (
    ClaimContext,
    DuplicateClaimHandler,
    FraudRingGraphHandler,
    PolicyLimitHandler,
    ScoringStrategyHandler,
)
from patterns.observer import ClaimEventSubject, ClickHouseAuditObserver, SIUInvestigatorObserver
from patterns.repository import IClaimRepository, InMemoryClaimRepository
from patterns.strategy import HybridGraphMLStrategy, IScoringStrategy, MLOnlyStrategy, RuleBasedStrategy

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Микросервис выявления мошенничества при страховых выплатах (Kafka + NetworkX + ML + Investigator API)",
)

# Инфраструктура и паттерны
fraud_graph = FraudNetworkGraph()
repository: IClaimRepository = InMemoryClaimRepository()
kafka_adapter = KafkaTopicAdapter(settings.kafka_bootstrap_servers)
ch_adapter = ClickHouseAnalyticsAdapter(settings.clickhouse_host, settings.clickhouse_port, settings.clickhouse_db)
pg_adapter = PostgreSQLClaimsAdapter(settings.postgres_dsn)

event_subject = ClaimEventSubject()
event_subject.attach(SIUInvestigatorObserver(repository, kafka_adapter))
event_subject.attach(ClickHouseAuditObserver(ch_adapter))

current_strategy_name = "hybrid"
current_strategy: IScoringStrategy = HybridGraphMLStrategy()


def _build_chain(strategy: IScoringStrategy) -> DuplicateClaimHandler:
    h_dup = DuplicateClaimHandler()
    h_limit = PolicyLimitHandler()
    h_ring = FraudRingGraphHandler()
    h_score = ScoringStrategyHandler(strategy)
    h_dup.set_next(h_limit).set_next(h_ring).set_next(h_score)
    return h_dup


chain_root = _build_chain(current_strategy)


def evaluate_claim_pipeline(event: InsuranceClaimEvent) -> ClaimEvaluationResult:
    start = time.perf_counter()

    kafka_adapter.publish(settings.kafka_topic_raw, key=event.claim_id, payload=event.model_dump())
    known_ids = repository.get_known_claim_ids()

    # Если заявка с таким ID уже была обработана, не загрязняем граф повторно
    if event.claim_id in known_ids:
        existing = repository.get_claim(event.claim_id)
        if existing is not None:
            ctx = ClaimContext(event, existing.graph_features, known_ids)
            res = chain_root.handle(ctx)
        else:
            gf = fraud_graph.register_and_extract(event)
            ctx = ClaimContext(event, gf, known_ids)
            res = chain_root.handle(ctx)
    else:
        gf = fraud_graph.register_and_extract(event)
        kafka_adapter.publish(
            settings.kafka_topic_enriched,
            key=event.claim_id,
            payload={"claim_id": event.claim_id, "graph_features": gf.model_dump()},
        )
        ctx = ClaimContext(event, gf, known_ids)
        res = chain_root.handle(ctx)

    if res is None:
        raise RuntimeError("Chain of Responsibility did not produce a ClaimEvaluationResult")

    res.processing_time_ms = round((time.perf_counter() - start) * 1000.0, 2)

    if res.is_fraud:
        fraud_graph.mark_fraud(event.claim_id)

    repository.save_evaluation(event, res)
    pg_adapter.write_record({"claim_id": res.claim_id, "decision": res.decision.value, "score": res.fraud_score})
    event_subject.notify(event, res)
    return res


@app.post("/api/v1/claims/evaluate", response_model=ClaimEvaluationResult, tags=["Scoring"])
def evaluate_claim(event: InsuranceClaimEvent):
    """Синхронная оценка страховой заявки с учетом графа связей и ML-модели."""
    return evaluate_claim_pipeline(event)


@app.post("/api/v1/claims/batch", response_model=BatchClaimsResponse, tags=["Scoring"])
def evaluate_claims_batch(request: BatchClaimsRequest):
    """Пакетная проверка массива страховых заявок."""
    results: List[ClaimEvaluationResult] = []
    approved = review = rejected = 0
    for claim in request.claims:
        res = evaluate_claim_pipeline(claim)
        results.append(res)
        if res.decision == ClaimDecision.APPROVED:
            approved += 1
        elif res.decision == ClaimDecision.MANUAL_REVIEW:
            review += 1
        else:
            rejected += 1
    return BatchClaimsResponse(
        total=len(results),
        approved_count=approved,
        review_count=review,
        rejected_count=rejected,
        results=results,
    )


@app.get("/api/v1/claims/{claim_id}/graph", tags=["Investigator API"])
def get_claim_graph(claim_id: str):
    """Возвращает граф связей (ego-graph радиуса 2) для расследования страхового случая."""
    data = fraud_graph.get_claim_subgraph(claim_id)
    if not data["found"]:
        raise HTTPException(status_code=404, detail="Claim not found in fraud graph")
    return data


@app.get("/api/v1/investigator/alerts", response_model=List[InvestigatorAlert], tags=["Investigator API"])
def get_investigator_alerts(limit: int = Query(50, ge=1, le=200)):
    """Лента инцидентов и подозрений для следователей службы безопасности (СИБ)."""
    return repository.get_alerts(limit=limit)


@app.get("/api/v1/metrics", response_model=AntifraudServiceMetrics, tags=["Analytics"])
def get_metrics():
    """Агрегированные метрики сервиса и графового движка."""
    nodes, edges = fraud_graph.stats()
    return repository.get_metrics(graph_nodes=nodes, graph_edges=edges)


@app.post("/api/v1/strategy", tags=["Configuration"])
def set_scoring_strategy(mode: str = Query(..., pattern="^(hybrid|ml_only|rules_only)$")):
    """Динамическое переключение стратегии скоринга."""
    global current_strategy, current_strategy_name, chain_root
    if mode == "hybrid":
        current_strategy = HybridGraphMLStrategy()
    elif mode == "ml_only":
        current_strategy = MLOnlyStrategy()
    else:
        current_strategy = RuleBasedStrategy()
    current_strategy_name = mode
    chain_root = _build_chain(current_strategy)
    return {"status": "ok", "active_strategy": current_strategy_name}


@app.get("/api/v1/health", tags=["System"])
def health_check():
    """Проверка доступности микросервиса."""
    nodes, edges = fraud_graph.stats()
    return {
        "status": "healthy",
        "service": settings.app_name,
        "strategy": current_strategy_name,
        "graph_nodes": nodes,
        "graph_edges": edges,
        "environment": settings.environment,
    }
