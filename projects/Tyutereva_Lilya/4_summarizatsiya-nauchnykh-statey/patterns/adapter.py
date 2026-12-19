from abc import ABC, abstractmethod
from typing import Dict, List
from models import ProcessedPaper, RawPaperInput


class IPaperSourceAdapter(ABC):
    """Паттерн Adapter: унифицированный сбор статей из открытых источников (arXiv / PubMed)."""

    @abstractmethod
    def fetch_papers(self, query: str, limit: int = 5) -> List[RawPaperInput]:
        pass


class OpenSourceArxivAdapter(IPaperSourceAdapter):
    """Адаптер источника открытых препринтов (arXiv / Semantic Scholar) с локальным демонстрационным каталогом."""

    def fetch_papers(self, query: str, limit: int = 5) -> List[RawPaperInput]:
        sample = [
            RawPaperInput(
                paper_id="arxiv-2501-001",
                source="arXiv",
                external_id="arXiv:2501.00101",
                title="Graph Neural Networks for Real-Time Insurance Fraud Detection",
                authors=["A. Ivanov", "E. Smirnova"],
                year=2025,
                category="cs.LG",
                abstract="Insurance fraud causes significant losses. We propose a heterogeneous GNN combining claim amounts and shared entity graphs.",
                full_text=(
                    "Insurance claim fraud rings remain a major challenge in financial services. "
                    "We propose a real-time heterogeneous graph neural network combined with gradient boosting features. "
                    "Experiments on 100k claims show our method achieves 0.96 ROC-AUC and outperforms tabular baselines by 11%. "
                    "A key limitation is graph latency under bursts exceeding 20k events per second."
                ),
            ),
            RawPaperInput(
                paper_id="arxiv-2501-002",
                source="SemanticScholar",
                external_id="S2:998123",
                title="Hybrid Retrieval-Augmented Generation for Technical Documentation",
                authors=["K. Petrov"],
                year=2025,
                category="cs.CL",
                abstract="Developers struggle to navigate large microservice docs. We introduce heading-aware chunking with RRF hybrid retrieval.",
                full_text=(
                    "Navigating large microservice documentation is a critical bottleneck for engineering teams. "
                    "We propose a heading-aware chunking framework paired with dense embeddings and BM25 Reciprocal Rank Fusion. "
                    "Our evaluation results achieve 0.92 MRR and reduce unsupported hallucinations below 3%. "
                    "Future work will address multi-modal architecture diagrams."
                ),
            ),
        ]
        return sample[:limit]


class ElasticsearchIndexAdapter:
    """Адаптер полнотекстового индекса Elasticsearch (с локальным fallback-индексом)."""

    def __init__(self, url: str, index_name: str) -> None:
        self.url = url
        self.index_name = index_name
        self.documents: Dict[str, ProcessedPaper] = {}

    def index_paper(self, paper: ProcessedPaper) -> None:
        self.documents[paper.paper_id] = paper

    def search(self, query: str, limit: int = 10) -> List[ProcessedPaper]:
        q = query.lower().strip()
        if not q:
            return list(self.documents.values())[:limit]
        matches = []
        for p in self.documents.values():
            haystack = f"{p.title} {p.category} {p.annotation.tldr if p.annotation else ''}".lower()
            if q in haystack:
                matches.append(p)
        return matches[:limit]


class PostgreSQLPapersAdapter:
    """Адаптер метаданных и аудита дедупликации в PostgreSQL."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self.rows: List[Dict[str, str]] = []

    def insert_audit(self, paper_id: str, content_hash: str, is_dup: bool) -> None:
        self.rows.append({"paper_id": paper_id, "hash": content_hash, "is_duplicate": str(is_dup)})
