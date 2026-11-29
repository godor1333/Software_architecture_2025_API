import time
import uuid
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class RawPaperInput(BaseModel):
    paper_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    source: str = "arXiv"  # arXiv, PubMed, SemanticScholar
    external_id: str = ""
    title: str
    authors: List[str] = []
    year: int = 2025
    category: str = "cs.LG"
    abstract: str
    full_text: str


class StructuredAnnotation(BaseModel):
    problem: str
    methodology: str
    key_results: str
    limitations: str
    tldr: str
    keywords: List[str] = []
    compression_ratio: float


class ProcessedPaper(BaseModel):
    paper_id: str
    source: str
    external_id: str
    title: str
    authors: List[str]
    year: int
    category: str
    content_hash: str
    is_duplicate: bool = False
    duplicate_of: Optional[str] = None
    annotation: Optional[StructuredAnnotation] = None
    strategy_used: str = ""
    indexed_at: float = Field(default_factory=time.time)
    processing_time_ms: float = 0.0


class BatchIngestRequest(BaseModel):
    papers: List[RawPaperInput]


class BatchIngestResponse(BaseModel):
    total_received: int
    unique_summarized: int
    duplicates_filtered: int
    failed_to_dlq: int
    results: List[ProcessedPaper]


class SummarizerAnalytics(BaseModel):
    total_ingested: int
    unique_papers: int
    duplicates_removed: int
    dlq_errors: int
    avg_compression_ratio: float
    avg_latency_ms: float
    top_categories: Dict[str, int] = {}
