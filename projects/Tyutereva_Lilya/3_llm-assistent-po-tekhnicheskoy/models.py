import time
import uuid
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class TechDocumentInput(BaseModel):
    doc_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    title: str
    service_name: str = "core-platform"
    version: str = "1.0"
    content: str
    source_url: Optional[str] = None


class DocumentChunk(BaseModel):
    chunk_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:10])
    doc_id: str
    doc_title: str
    service_name: str
    version: str
    section_title: str
    chunk_index: int
    text: str
    vector: List[float] = []


class IngestionResult(BaseModel):
    doc_id: str
    title: str
    chunks_created: int
    status: str
    latency_ms: float


class ChatAskRequest(BaseModel):
    query: str
    session_id: str = "default-session"
    top_k: int = Field(3, ge=1, le=10)
    strategy: str = "hybrid_rrf"  # dense_vector | bm25_keyword | hybrid_rrf
    service_filter: Optional[str] = None


class RetrievedSource(BaseModel):
    doc_id: str
    doc_title: str
    service_name: str
    section_title: str
    chunk_index: int
    similarity_score: float
    snippet: str


class ChatAskResponse(BaseModel):
    session_id: str
    query: str
    answer: str
    grounded: bool
    sources: List[RetrievedSource]
    strategy_used: str
    history_turns: int
    latency_ms: float


class ChatTurn(BaseModel):
    role: str
    content: str
    timestamp: float = Field(default_factory=time.time)


class RAGMetrics(BaseModel):
    total_documents: int
    total_chunks: int
    total_queries: int
    grounded_responses: int
    refused_hallucinations: int
    avg_latency_ms: float
