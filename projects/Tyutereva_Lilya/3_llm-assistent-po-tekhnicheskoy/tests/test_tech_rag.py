from fastapi.testclient import TestClient
from api.main import app
from models import TechDocumentInput
from rag.chunker import HeadingAwareChunker
from rag.embedder import TechEmbeddingEngine

client = TestClient(app)


def test_health_endpoint():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["embedding_dim"] == 384


def test_heading_aware_chunker_preserves_sections():
    doc = TechDocumentInput(
        doc_id="d-chunk",
        title="API Guide",
        content="# Auth\nJWT tokens expire in 15 minutes.\n## Rate Limits\nLimit is 100 req/min.",
    )
    chunks = HeadingAwareChunker(chunk_size_words=30, overlap_words=5).chunk_document(doc)
    assert len(chunks) == 2
    assert chunks[0].section_title == "Auth"
    assert chunks[1].section_title == "Rate Limits"


def test_embedding_dimension_and_similarity():
    eng = TechEmbeddingEngine(384)
    v1 = eng.embed("Настройка Kafka DLQ и retry backoff")
    v2 = eng.embed("Kafka dead letter queue retry configuration")
    v3 = eng.embed("Рецепт яблочного пирога в духовке")
    assert len(v1) == 384
    assert eng.cosine_similarity(v1, v2) > eng.cosine_similarity(v1, v3)


def test_ingest_and_conversational_rag_with_sources():
    ingest_resp = client.post(
        "/api/v1/docs/ingest",
        json={
            "doc_id": "doc-test-gw",
            "title": "Payment Gateway Docs",
            "service_name": "payments",
            "version": "2.1",
            "content": "# Авторизация\nДля доступа к API передавайте заголовок Authorization: Bearer JWT. Срок действия токена составляет 15 минут.\n## Идемпотентность\nИспользуйте заголовок Idempotency-Key для безопасных повторов платежа.",
        },
    )
    assert ingest_resp.status_code == 200
    assert ingest_resp.json()["chunks_created"] >= 2

    q1 = client.post(
        "/api/v1/chat/ask",
        json={"query": "Какой заголовок нужен для авторизации и сколько живет токен?", "session_id": "s-1", "top_k": 2},
    )
    assert q1.status_code == 200
    d1 = q1.json()
    assert d1["grounded"] is True
    assert len(d1["sources"]) >= 1
    assert d1["sources"][0]["doc_title"] == "Payment Gateway Docs"

    # Follow-up вопрос в той же диалоговой сессии
    q2 = client.post(
        "/api/v1/chat/ask",
        json={"query": "А для повторов?", "session_id": "s-1", "top_k": 2},
    )
    assert q2.status_code == 200
    assert q2.json()["history_turns"] == 4

    hist = client.get("/api/v1/chat/history/s-1")
    assert hist.status_code == 200
    assert len(hist.json()) == 4


def test_hallucination_guard_refuses_irrelevant_query():
    resp = client.post(
        "/api/v1/chat/ask",
        json={"query": "Сколько спутников у планеты Юпитер?", "session_id": "s-oos", "top_k": 2},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["grounded"] is False
    assert "не найдено" in data["answer"].lower()
