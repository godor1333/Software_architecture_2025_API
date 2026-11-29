import json
import math
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from models import ChatAskRequest, TechDocumentInput
from patterns.facade import TechDocsAssistantFacade


CORPUS = [
    TechDocumentInput(
        doc_id="doc-auth",
        title="Auth Gateway Specification",
        service_name="auth-gateway",
        version="2.4",
        content=(
            "# Аутентификация и JWT\n"
            "Сервис auth-gateway выпускает короткоживущие JWT access-токены (TTL 15 минут) с подписью RS256 и refresh-токены сроком 7 дней. "
            "Для проверки подписи микросервисы загружают публичный ключ с эндпоинта /.well-known/jwks.json и кэшируют его в Redis на 1 час.\n\n"
            "## Ротация ключей и Rate Limiting\n"
            "При превышении лимита 100 запросов в минуту с одного IP шлюз возвращает HTTP 429 Too Many Requests и заголовок Retry-After."
        ),
    ),
    TechDocumentInput(
        doc_id="doc-kafka",
        title="Event Bus & Kafka Guidelines",
        service_name="event-bus",
        version="1.8",
        content=(
            "# Настройка Kafka и DLQ\n"
            "Все доменные события публикуются в топики с ключом партиционирования entity_id для сохранения порядка. "
            "Консьюмеры обязаны быть идемпотентными и использовать manual commit после записи в PostgreSQL.\n\n"
            "## Обработка сбоев и Retries\n"
            "При временной ошибке применяется exponential backoff (100 мс, 500 мс, 2000 мс). После 3 неудачных попыток сообщение отправляется в Dead Letter Queue топик *.dlq."
        ),
    ),
    TechDocumentInput(
        doc_id="doc-pgvector",
        title="Vector Search Architecture",
        service_name="rag-core",
        version="3.0",
        content=(
            "# Хранение эмбеддингов в pgvector и Qdrant\n"
            "Документация разбивается на чанки по 90 слов с перекрытием 20 слов и сохранением заголовка Markdown-раздела. "
            "Для поиска используется косинусное расстояние (Cosine) и индекс HNSW с параметрами m=16, ef_construction=100.\n\n"
            "## Гибридный поиск и Reranking\n"
            "Гибридный поиск объединяет плотные векторы 384D и лексический BM25 через алгоритм Reciprocal Rank Fusion (RRF)."
        ),
    ),
    TechDocumentInput(
        doc_id="doc-deploy",
        title="Kubernetes & Docker Deployment Runbook",
        service_name="platform-ops",
        version="1.5",
        content=(
            "# Деплой сервисов в Kubernetes\n"
            "Каждый микросервис поставляется в Docker-образе python:3.12-slim с настроенными liveness и readiness пробами на эндпоинте /api/v1/health. "
            "Обновление выполняется по стратегии RollingUpdate с maxUnavailable=0 и maxSurge=1.\n\n"
            "## Хранение артефактов в MinIO\n"
            "Исходные PDF и Markdown-файлы документации архивируются в бакет MinIO S3 tech-docs-raw с версионированием объектов."
        ),
    ),
]

EVAL_QUERIES = [
    ("Какой алгоритм подписи и TTL используются для JWT access токенов?", "doc-auth"),
    ("Что возвращает шлюз при превышении лимита входящих обращений?", "doc-auth"),
    ("Как работает защита от сбоев при обработке сообщений с повторными попытками?", "doc-kafka"),
    ("Какой ключ партиционирования гарантирует порядок событий в брокере?", "doc-kafka"),
    ("Какие параметры графового индекса применяются в векторной базе?", "doc-pgvector"),
    ("Как устроен гибридный поиск в RAG сервисе?", "doc-pgvector"),
    ("Какая стратегия бесшовного обновления используется при деплое?", "doc-deploy"),
    ("Куда архивируются оригиналы файлов документации в облачном хранилище?", "doc-deploy"),
    ("Как кэшируется публичный ключ проверки подписи в памяти?", "doc-auth"),
    ("На каком адресе проверяется готовность контейнера в k8s?", "doc-deploy"),
]

OUT_OF_SCOPE_QUERIES = [
    "Какой рецепт приготовления борща по ГОСТу?",
    "Какая погода была в Токио в прошлом марте?",
    "Сколько стоит билет на поезд Москва-Сочи?",
]


def _evaluate_strategy(facade: TechDocsAssistantFacade, strategy_name: str) -> dict:
    hits_1 = hits_3 = hits_5 = 0
    rr_sum = 0.0
    ndcg_sum = 0.0

    for query, expected_doc_id in EVAL_QUERIES:
        resp = facade.ask(ChatAskRequest(query=query, session_id=f"eval-{strategy_name}", top_k=5, strategy=strategy_name))
        ranked_docs = [s.doc_id for s in resp.sources]
        if ranked_docs[:1] == [expected_doc_id]:
            hits_1 += 1
        if expected_doc_id in ranked_docs[:3]:
            hits_3 += 1
        if expected_doc_id in ranked_docs[:5]:
            hits_5 += 1
        if expected_doc_id in ranked_docs:
            rank = ranked_docs.index(expected_doc_id) + 1
            rr_sum += 1.0 / rank
            ndcg_sum += 1.0 / math.log2(rank + 1)

    n = len(EVAL_QUERIES)
    return {
        "hit_at_1": round(hits_1 / n, 4),
        "hit_at_3": round(hits_3 / n, 4),
        "hit_at_5": round(hits_5 / n, 4),
        "mrr": round(rr_sum / n, 4),
        "ndcg_at_5": round(ndcg_sum / n, 4),
    }


def run_benchmark() -> dict:
    facade = TechDocsAssistantFacade()
    for doc in CORPUS:
        facade.ingest_document(doc)

    bm25_m = _evaluate_strategy(facade, "bm25_keyword")
    dense_m = _evaluate_strategy(facade, "dense_vector")
    hybrid_m = _evaluate_strategy(facade, "hybrid_rrf")

    refused = 0
    for q in OUT_OF_SCOPE_QUERIES:
        resp = facade.ask(ChatAskRequest(query=q, session_id="oos-eval", top_k=3, strategy="hybrid_rrf"))
        if not resp.grounded:
            refused += 1

    metrics = {
        "corpus_docs": len(CORPUS),
        "corpus_chunks": facade.get_metrics().total_chunks,
        "eval_queries": len(EVAL_QUERIES),
        "out_of_scope_queries": len(OUT_OF_SCOPE_QUERIES),
        "hallucination_refusal_rate": round(refused / len(OUT_OF_SCOPE_QUERIES), 4),
        "bm25_baseline": bm25_m,
        "dense_vector": dense_m,
        "hybrid_rrf": hybrid_m,
    }

    cur_dir = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(cur_dir, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    fig_dir = os.path.join(os.path.dirname(cur_dir), "reports", "figures")
    os.makedirs(fig_dir, exist_ok=True)
    labels = ["Hit@1", "Hit@3", "MRR", "NDCG@5"]
    bm_vals = [bm25_m["hit_at_1"], bm25_m["hit_at_3"], bm25_m["mrr"], bm25_m["ndcg_at_5"]]
    dn_vals = [dense_m["hit_at_1"], dense_m["hit_at_3"], dense_m["mrr"], dense_m["ndcg_at_5"]]
    hy_vals = [hybrid_m["hit_at_1"], hybrid_m["hit_at_3"], hybrid_m["mrr"], hybrid_m["ndcg_at_5"]]

    x = range(len(labels))
    w = 0.25
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    ax.bar([i - w for i in x], bm_vals, width=w, label="BM25 (Baseline)")
    ax.bar(x, dn_vals, width=w, label="Dense 384D")
    ax.bar([i + w for i in x], hy_vals, width=w, label="Hybrid RRF")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 1.12)
    ax.set_title("RAG Retrieval Quality Comparison on Technical Documentation")
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    plt.tight_layout()
    plt.savefig(os.path.join(fig_dir, "rag_benchmark.png"), dpi=150)
    plt.close(fig)

    print("RAG Benchmark complete:", json.dumps(metrics, ensure_ascii=False, indent=2))
    return metrics


if __name__ == "__main__":
    run_benchmark()
