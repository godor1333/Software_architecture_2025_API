import time
from typing import Dict, List
from config import settings
from models import ChatAskRequest, ChatAskResponse, ChatTurn, IngestionResult, RAGMetrics, TechDocumentInput
from patterns.adapter import GroundedTechLLMAdapter, MinIODocAdapter, QdrantPgVectorFallbackAdapter
from patterns.pipeline import DocIngestionPipeline
from patterns.repository import InMemoryDocRepository
from patterns.strategy import BM25KeywordStrategy, DenseVectorStrategy, HybridRRFStrategy, IRetrievalStrategy
from rag.chunker import HeadingAwareChunker
from rag.embedder import TechEmbeddingEngine


class TechDocsAssistantFacade:
    """Паттерн Facade: единая точка входа для индексации документации и диалогового RAG-поиска."""

    def __init__(self) -> None:
        self.chunker = HeadingAwareChunker(settings.chunk_size_words, settings.chunk_overlap_words)
        self.embedder = TechEmbeddingEngine(settings.embedding_dimension)
        self.vector_adapter = QdrantPgVectorFallbackAdapter(settings.qdrant_url, settings.qdrant_collection)
        self.minio_adapter = MinIODocAdapter(settings.minio_endpoint, settings.minio_bucket)
        self.llm_adapter = GroundedTechLLMAdapter(settings.min_relevance_score)
        self.repository = InMemoryDocRepository()
        self.pipeline = DocIngestionPipeline(
            chunker=self.chunker,
            embedder=self.embedder,
            vector_adapter=self.vector_adapter,
            minio_adapter=self.minio_adapter,
            repository=self.repository,
        )
        self._strategies: Dict[str, IRetrievalStrategy] = {
            "dense_vector": DenseVectorStrategy(),
            "bm25_keyword": BM25KeywordStrategy(),
            "hybrid_rrf": HybridRRFStrategy(),
        }

    def ingest_document(self, doc: TechDocumentInput) -> IngestionResult:
        return self.pipeline.run(doc)

    def ask(self, req: ChatAskRequest) -> ChatAskResponse:
        t0 = time.perf_counter()
        strategy = self._strategies.get(req.strategy, self._strategies["hybrid_rrf"])
        history = self.repository.get_history(req.session_id)

        # Учитываем предыдущий вопрос пользователя при коротких уточняющих репликах
        effective_query = req.query
        user_turns = [t.content for t in history if t.role == "user"]
        history_summary = ""
        if user_turns and len(req.query.split()) <= 5:
            effective_query = f"{user_turns[-1]} {req.query}"
            history_summary = user_turns[-1]

        q_vec = self.embedder.embed(effective_query)
        chunks = self.vector_adapter.all_chunks(service_filter=req.service_filter)
        sources = strategy.retrieve(effective_query, q_vec, chunks, req.top_k)

        answer, grounded = self.llm_adapter.generate_answer(req.query, sources, history_summary)
        self.repository.append_turn(req.session_id, "user", req.query)
        self.repository.append_turn(req.session_id, "assistant", answer)

        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        self.repository.record_query(grounded=grounded, latency_ms=elapsed)

        return ChatAskResponse(
            session_id=req.session_id,
            query=req.query,
            answer=answer,
            grounded=grounded,
            sources=sources,
            strategy_used=req.strategy if req.strategy in self._strategies else "hybrid_rrf",
            history_turns=len(self.repository.get_history(req.session_id)),
            latency_ms=elapsed,
        )

    def get_session_history(self, session_id: str) -> List[ChatTurn]:
        return self.repository.get_history(session_id)

    def list_documents(self) -> List[TechDocumentInput]:
        return self.repository.list_documents()

    def get_metrics(self) -> RAGMetrics:
        return self.repository.get_metrics()
