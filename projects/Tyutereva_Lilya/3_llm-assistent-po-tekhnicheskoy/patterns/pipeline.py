import time
from typing import Any, Dict, List
from config import settings
from models import IngestionResult, TechDocumentInput
from patterns.adapter import IVectorStoreAdapter, MinIODocAdapter
from patterns.repository import IDocRepository
from rag.chunker import HeadingAwareChunker
from rag.embedder import TechEmbeddingEngine


class DocIngestionPipeline:
    """Паттерн Pipeline: загрузка -> сохранение оригинала -> чанкинг -> эмбеддинги -> индекс -> Kafka-событие."""

    def __init__(
        self,
        chunker: HeadingAwareChunker,
        embedder: TechEmbeddingEngine,
        vector_adapter: IVectorStoreAdapter,
        minio_adapter: MinIODocAdapter,
        repository: IDocRepository,
    ) -> None:
        self.chunker = chunker
        self.embedder = embedder
        self.vector_adapter = vector_adapter
        self.minio_adapter = minio_adapter
        self.repository = repository
        self.kafka_log: List[Dict[str, Any]] = []

    def run(self, doc: TechDocumentInput) -> IngestionResult:
        t0 = time.perf_counter()
        if not doc.content.strip():
            raise ValueError("Document content cannot be empty")

        # 1. Сохраняем сырой документ в MinIO S3
        s3_uri = self.minio_adapter.put_document(doc)

        # 2. Заголовочно-зависимый чанкинг
        chunks = self.chunker.chunk_document(doc)

        # 3. Генерация 384D эмбеддингов
        for ch in chunks:
            ch.vector = self.embedder.embed(ch.text)

        # 4. Запись в Qdrant/pgvector
        self.vector_adapter.upsert_chunks(chunks)
        self.repository.save_document(doc, len(chunks))

        # 5. Публикация события индексации в Kafka
        self.kafka_log.append({
            "topic": settings.kafka_topic_indexed,
            "doc_id": doc.doc_id,
            "s3_uri": s3_uri,
            "chunks_count": len(chunks),
        })

        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return IngestionResult(
            doc_id=doc.doc_id,
            title=doc.title,
            chunks_created=len(chunks),
            status="INDEXED",
            latency_ms=elapsed,
        )
