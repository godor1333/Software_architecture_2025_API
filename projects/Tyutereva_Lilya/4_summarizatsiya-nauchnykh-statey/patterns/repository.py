from abc import ABC, abstractmethod
import threading
from typing import Dict, List, Optional
from models import ProcessedPaper, SummarizerAnalytics


class IPaperRepository(ABC):
    """Паттерн Repository: хранилище обработанных статей и аналитики суммаризации."""

    @abstractmethod
    def save(self, paper: ProcessedPaper) -> None:
        pass

    @abstractmethod
    def get(self, paper_id: str) -> Optional[ProcessedPaper]:
        pass

    @abstractmethod
    def record_dlq(self) -> None:
        pass

    @abstractmethod
    def get_analytics(self) -> SummarizerAnalytics:
        pass


class InMemoryPaperRepository(IPaperRepository):
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._papers: Dict[str, ProcessedPaper] = {}
        self._total_ingested = 0
        self._dups = 0
        self._dlq = 0
        self._latencies: List[float] = []
        self._compressions: List[float] = []
        self._categories: Dict[str, int] = {}

    def save(self, paper: ProcessedPaper) -> None:
        with self._lock:
            self._total_ingested += 1
            self._latencies.append(paper.processing_time_ms)
            if paper.is_duplicate:
                self._dups += 1
            else:
                self._papers[paper.paper_id] = paper
                self._categories[paper.category] = self._categories.get(paper.category, 0) + 1
                if paper.annotation:
                    self._compressions.append(paper.annotation.compression_ratio)

    def get(self, paper_id: str) -> Optional[ProcessedPaper]:
        with self._lock:
            return self._papers.get(paper_id)

    def record_dlq(self) -> None:
        with self._lock:
            self._dlq += 1

    def get_analytics(self) -> SummarizerAnalytics:
        with self._lock:
            avg_comp = round(sum(self._compressions) / len(self._compressions), 3) if self._compressions else 0.0
            avg_lat = round(sum(self._latencies) / len(self._latencies), 2) if self._latencies else 0.0
            return SummarizerAnalytics(
                total_ingested=self._total_ingested,
                unique_papers=len(self._papers),
                duplicates_removed=self._dups,
                dlq_errors=self._dlq,
                avg_compression_ratio=avg_comp,
                avg_latency_ms=avg_lat,
                top_categories=dict(self._categories),
            )
