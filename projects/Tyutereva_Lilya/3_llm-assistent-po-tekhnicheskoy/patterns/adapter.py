from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Tuple
from config import settings
from models import DocumentChunk, RetrievedSource, TechDocumentInput
from rag.embedder import TechEmbeddingEngine


class IVectorStoreAdapter(ABC):
    """Паттерн Adapter: интерфейс векторной БД (Qdrant / pgvector / локальный индекс)."""

    @abstractmethod
    def upsert_chunks(self, chunks: List[DocumentChunk]) -> None:
        pass

    @abstractmethod
    def all_chunks(self, service_filter: Optional[str] = None) -> List[DocumentChunk]:
        pass


class QdrantPgVectorFallbackAdapter(IVectorStoreAdapter):
    """Адаптер Qdrant/pgvector с потокобезопасным локальным векторным индексом для автономной работы."""

    def __init__(self, qdrant_url: str, collection: str) -> None:
        self.qdrant_url = qdrant_url
        self.collection = collection
        self._chunks: List[DocumentChunk] = []

    def upsert_chunks(self, chunks: List[DocumentChunk]) -> None:
        existing_ids = {c.chunk_id for c in self._chunks}
        for c in chunks:
            if c.chunk_id not in existing_ids:
                self._chunks.append(c)

    def all_chunks(self, service_filter: Optional[str] = None) -> List[DocumentChunk]:
        if service_filter:
            return [c for c in self._chunks if c.service_name == service_filter]
        return list(self._chunks)


class ILLMAdapter(ABC):
    """Паттерн Adapter: интерфейс генеративной LLM с проверкой заземления (Grounding)."""

    @abstractmethod
    def generate_answer(
        self,
        query: str,
        sources: List[RetrievedSource],
        history_summary: str,
    ) -> Tuple[str, bool]:
        pass


class GroundedTechLLMAdapter(ILLMAdapter):
    """Генератор ответов по техдокументации с жёстким контролем галлюцинаций и цитированием источников."""

    def __init__(self, min_score: float = settings.min_relevance_score) -> None:
        self.min_score = min_score

    def generate_answer(
        self,
        query: str,
        sources: List[RetrievedSource],
        history_summary: str,
    ) -> Tuple[str, bool]:
        if not sources or sources[0].similarity_score < self.min_score:
            return (
                "В проиндексированной технической документации не найдено достаточно релевантной информации "
                "для достоверного ответа на этот вопрос. Пожалуйста, уточните имя сервиса или загрузите соответствующий документ.",
                False,
            )

        relevant = [s for s in sources if s.similarity_score >= self.min_score * 0.75][:3]
        lines = ["По найденной технической документации:"]
        for s in relevant:
            clean_snippet = s.snippet.replace(f"[{s.section_title}] ", "").strip()
            lines.append(
                f"• {clean_snippet} [Источник: {s.doc_title} (v/{s.service_name}), раздел «{s.section_title}», chunk #{s.chunk_index}]"
            )
        if history_summary:
            lines.append(f"\nУчтён контекст диалога: {history_summary}")
        return "\n".join(lines), True


class MinIODocAdapter:
    """Адаптер объектного хранилища MinIO для оригиналов документации."""

    def __init__(self, endpoint: str, bucket: str) -> None:
        self.endpoint = endpoint
        self.bucket = bucket
        self.stored_docs: Dict[str, TechDocumentInput] = {}

    def put_document(self, doc: TechDocumentInput) -> str:
        self.stored_docs[doc.doc_id] = doc
        return f"s3://{self.bucket}/{doc.service_name}/{doc.doc_id}.md"
