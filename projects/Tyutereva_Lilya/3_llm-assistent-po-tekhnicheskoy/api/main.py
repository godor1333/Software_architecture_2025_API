from typing import List
from fastapi import FastAPI, HTTPException
from config import settings
from models import (
    ChatAskRequest,
    ChatAskResponse,
    ChatTurn,
    IngestionResult,
    RAGMetrics,
    TechDocumentInput,
)
from patterns.facade import TechDocsAssistantFacade

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Диалоговый LLM-ассистент по технической документации с RAG и указанием первоисточников",
)

facade = TechDocsAssistantFacade()


@app.post("/api/v1/docs/ingest", response_model=IngestionResult, tags=["Ingestion"])
def ingest_documentation(doc: TechDocumentInput):
    """Индексация документа: сохранение в MinIO, чанкинг по разделам и запись в Qdrant/pgvector."""
    try:
        return facade.ingest_document(doc)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.post("/api/v1/chat/ask", response_model=ChatAskResponse, tags=["Conversational RAG"])
def ask_assistant(request: ChatAskRequest):
    """Ответ на вопрос по документации с возвратом цитируемых источников и ведением истории сессии."""
    if not request.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")
    return facade.ask(request)


@app.get("/api/v1/chat/history/{session_id}", response_model=List[ChatTurn], tags=["Conversational RAG"])
def get_chat_history(session_id: str):
    """История диалога для указанной сессии."""
    return facade.get_session_history(session_id)


@app.get("/api/v1/docs", response_model=List[TechDocumentInput], tags=["Library"])
def list_documents():
    """Список проиндексированных технических документов."""
    return facade.list_documents()


@app.get("/api/v1/metrics", response_model=RAGMetrics, tags=["Analytics"])
def get_rag_metrics():
    """Метрики RAG-индекса и качества ответов."""
    return facade.get_metrics()


@app.get("/api/v1/health", tags=["System"])
def health_check():
    return {
        "status": "healthy",
        "service": settings.app_name,
        "embedding_dim": settings.embedding_dimension,
        "qdrant_collection": settings.qdrant_collection,
    }
