from typing import List
from fastapi import FastAPI, HTTPException, Query
from config import settings
from models import (
    BatchIngestRequest,
    BatchIngestResponse,
    ProcessedPaper,
    RawPaperInput,
    SummarizerAnalytics,
)
from nlp.deduplicator import PaperDeduplicator
from patterns.adapter import ElasticsearchIndexAdapter, OpenSourceArxivAdapter, PostgreSQLPapersAdapter
from patterns.pipeline import PaperSummarizationPipeline
from patterns.producer_consumer import ProducerConsumerBroker
from patterns.repository import InMemoryPaperRepository
from patterns.strategy import HuggingFaceBartStrategy, LeadBaselineStrategy, TextRankStructuredStrategy

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Микросервис сбора, дедупликации и структурированной суммаризации научных статей",
)

deduplicator = PaperDeduplicator()
repository = InMemoryPaperRepository()
es_adapter = ElasticsearchIndexAdapter(settings.elasticsearch_url, settings.elasticsearch_index)
pg_adapter = PostgreSQLPapersAdapter(settings.postgres_dsn)
arxiv_adapter = OpenSourceArxivAdapter()

active_strategy_name = "textrank_structured"
pipeline = PaperSummarizationPipeline(
    deduplicator=deduplicator,
    strategy=TextRankStructuredStrategy(),
    es_adapter=es_adapter,
    pg_adapter=pg_adapter,
    repository=repository,
)


@app.post("/api/v1/papers/ingest", response_model=ProcessedPaper, tags=["Ingestion"])
def ingest_paper(paper: RawPaperInput):
    """Прием, дедупликация, структурированная аннотация и индексация научной статьи."""
    try:
        return pipeline.run(paper)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.post("/api/v1/papers/batch", response_model=BatchIngestResponse, tags=["Ingestion"])
def ingest_papers_batch(request: BatchIngestRequest):
    """Асинхронная пакетная обработка через паттерн Producer-Consumer с очередью и DLQ."""
    broker = ProducerConsumerBroker(pipeline=pipeline, num_workers=2)
    broker.start()
    for p in request.papers:
        broker.produce(p)
    broker.drain()
    broker.stop()

    unique_cnt = sum(1 for r in broker.processed_results if not r.is_duplicate)
    dup_cnt = sum(1 for r in broker.processed_results if r.is_duplicate)
    return BatchIngestResponse(
        total_received=len(request.papers),
        unique_summarized=unique_cnt,
        duplicates_filtered=dup_cnt,
        failed_to_dlq=len(broker.dlq_messages),
        results=broker.processed_results,
    )


@app.post("/api/v1/papers/harvest", response_model=List[ProcessedPaper], tags=["Ingestion"])
def harvest_open_sources(query: str = Query("fraud graph"), limit: int = Query(2, ge=1, le=5)):
    """Сбор и обработка статей из адаптера открытых источников (arXiv / Semantic Scholar)."""
    papers = arxiv_adapter.fetch_papers(query=query, limit=limit)
    return [pipeline.run(p) for p in papers]


@app.get("/api/v1/papers/search", response_model=List[ProcessedPaper], tags=["Search"])
def search_papers(q: str = Query("")):
    """Полнотекстовый поиск проиндексированных аннотаций в Elasticsearch."""
    return es_adapter.search(q)


@app.get("/api/v1/papers/{paper_id}", response_model=ProcessedPaper, tags=["Search"])
def get_paper(paper_id: str):
    p = repository.get(paper_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Paper not found")
    return p


@app.get("/api/v1/analytics", response_model=SummarizerAnalytics, tags=["Analytics"])
def get_analytics():
    return repository.get_analytics()


@app.post("/api/v1/strategy", tags=["Configuration"])
def switch_summarization_strategy(mode: str = Query(..., pattern="^(textrank_structured|lead_baseline|hf_bart)$")):
    global active_strategy_name
    active_strategy_name = mode
    if mode == "lead_baseline":
        pipeline.strategy = LeadBaselineStrategy()
    elif mode == "hf_bart":
        pipeline.strategy = HuggingFaceBartStrategy()
    else:
        pipeline.strategy = TextRankStructuredStrategy()
    return {"status": "ok", "active_strategy": active_strategy_name}


@app.get("/api/v1/health", tags=["System"])
def health_check():
    return {
        "status": "healthy",
        "service": settings.app_name,
        "strategy": active_strategy_name,
        "es_index": settings.elasticsearch_index,
    }
