from abc import ABC, abstractmethod
import threading
from typing import Dict, List
from models import ChatTurn, RAGMetrics, TechDocumentInput


class IDocRepository(ABC):
    """Паттерн Repository: хранение метаданных документации, сессий диалогов и метрик."""

    @abstractmethod
    def save_document(self, doc: TechDocumentInput, chunk_count: int) -> None:
        pass

    @abstractmethod
    def list_documents(self) -> List[TechDocumentInput]:
        pass

    @abstractmethod
    def append_turn(self, session_id: str, role: str, content: str) -> None:
        pass

    @abstractmethod
    def get_history(self, session_id: str) -> List[ChatTurn]:
        pass

    @abstractmethod
    def record_query(self, grounded: bool, latency_ms: float) -> None:
        pass

    @abstractmethod
    def get_metrics(self) -> RAGMetrics:
        pass


class InMemoryDocRepository(IDocRepository):
    """Потокобезопасное хранилище документов и диалоговых сессий."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._docs: Dict[str, TechDocumentInput] = {}
        self._total_chunks = 0
        self._sessions: Dict[str, List[ChatTurn]] = {}
        self._latencies: List[float] = []
        self._grounded_count = 0
        self._refused_count = 0

    def save_document(self, doc: TechDocumentInput, chunk_count: int) -> None:
        with self._lock:
            self._docs[doc.doc_id] = doc
            self._total_chunks += chunk_count

    def list_documents(self) -> List[TechDocumentInput]:
        with self._lock:
            return list(self._docs.values())

    def append_turn(self, session_id: str, role: str, content: str) -> None:
        with self._lock:
            self._sessions.setdefault(session_id, []).append(ChatTurn(role=role, content=content))

    def get_history(self, session_id: str) -> List[ChatTurn]:
        with self._lock:
            return list(self._sessions.get(session_id, []))

    def record_query(self, grounded: bool, latency_ms: float) -> None:
        with self._lock:
            self._latencies.append(latency_ms)
            if grounded:
                self._grounded_count += 1
            else:
                self._refused_count += 1

    def get_metrics(self) -> RAGMetrics:
        with self._lock:
            total_q = len(self._latencies)
            avg_lat = round(sum(self._latencies) / total_q, 2) if total_q else 0.0
            return RAGMetrics(
                total_documents=len(self._docs),
                total_chunks=self._total_chunks,
                total_queries=total_q,
                grounded_responses=self._grounded_count,
                refused_hallucinations=self._refused_count,
                avg_latency_ms=avg_lat,
            )
