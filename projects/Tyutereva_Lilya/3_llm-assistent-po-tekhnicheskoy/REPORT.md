# Отчёт по проекту №3: LLM-ассистент по технической документации

**Студент:** Лиля Тютерева  
**Дисциплина:** Архитектура программного обеспечения  
**Стек технологий:** Python 3.12, FastAPI, LLM Grounding, 384D Embeddings, pgvector / Qdrant, Apache Kafka, MinIO, Docker / Docker Compose  

---

## 1. Постановка задачи

### 1.1. Проблема и цель
Разработчикам и DevOps-инженерам приходится искать ответы в десятках Markdown-спецификаций, runbook'ов и API-описаний. Обычный поиск по ключевым словам не учитывает синонимы и русско-английскую терминологию, а неподкреплённая источниками LLM склонна к галлюцинациям.  
**Цель проекта** — создать микросервисного диалогового RAG-ассистента по технической документации, который индексирует документы с сохранением структуры разделов и отвечает на вопросы со строгим указанием первоисточников.

### 1.2. Требования и ограничения
- Сохранение привязки каждого фрагмента к документу, сервису и заголовку раздела (`section_title`).
- Поддержка диалоговых сессий (`session_id`) для уточняющих вопросов.
- Обязательный отказ от ответа при отсутствии релевантных фрагментов ниже порога `min_relevance_score = 0.22`.

### 1.3. Входные и выходные данные
- **Входные данные:** Markdown-документы (`TechDocumentInput`) и пользовательские запросы (`ChatAskRequest` с `session_id`, `top_k`, `strategy`).
- **Выходные данные (`ChatAskResponse`):** сгенерированный ответ `answer`, флаг достоверности `grounded`, массив цитат `sources` (`doc_title`, `section_title`, `similarity_score`, `snippet`), число реплик в сессии.

---

## 2. Архитектура системы

### 2.1. C4 Диаграмма контейнеров (Mermaid)

```mermaid
graph TD
    Dev(["Инженер / Разработчик"]) -->|"POST /api/v1/chat/ask"| API["FastAPI Tech Docs RAG API"]
    CI(["CI/CD Pipeline"]) -->|"POST /api/v1/docs/ingest"| API

    subgraph Boundary["Technical RAG Boundary"]
        API -->|"Единый интерфейс"| Facade["TechDocsAssistantFacade"]
        Facade -->|"Pipeline индексации"| Pipe["DocIngestionPipeline"]
        Pipe -->|"1. Оригинал файла"| MinIO[("MinIO S3: tech-docs-raw")]
        Pipe -->|"2. Заголовочный чанкинг"| Chunker["HeadingAwareChunker"]
        Pipe -->|"3. 384D эмбеддинги"| Emb["TechEmbeddingEngine"]
        Pipe -->|"4. Векторный индекс"| VecDB[("Qdrant / pgvector")]
        Pipe -->|"5. Событие индексации"| Kafka[("Kafka: docs.indexed")]
        Facade -->|"Поиск контекста"| Strat["Hybrid RRF / Dense / BM25"]
        Facade -->|"Заземлённая генерация"| LLM["GroundedTechLLMAdapter"]
    end
```

---

## 3. Kafka / Streaming архитектура

| Топик | Partitions | Replication | Формат | Назначение |
|---|:---:|:---:|:---:|---|
| `docs.ingestion.raw` | 6 | 3 | JSON | Очередь новых версий документации из Git/CI |
| `docs.indexed` | 4 | 3 | JSON | События завершения чанкинга и записи в Qdrant |
| `docs.dlq` | 2 | 3 | JSON + Error | Ошибки парсинга и пустые документы |

---

## 4. Хранилища данных

- **Qdrant / PostgreSQL pgvector:** хранение 384-мерных L2-нормализованных векторов с HNSW-индексом (`m=16, ef_construction=100`) и фильтрацией по `service_name`.
- **MinIO (S3):** архив исходных версий Markdown/PDF-документации.

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS tech_doc_chunks (
    chunk_id VARCHAR(32) PRIMARY KEY,
    doc_id VARCHAR(64) NOT NULL,
    service_name VARCHAR(64) NOT NULL,
    section_title TEXT NOT NULL,
    content TEXT NOT NULL,
    embedding vector(384) NOT NULL
);
CREATE INDEX idx_chunks_hnsw ON tech_doc_chunks USING hnsw (embedding vector_cosine_ops);
```

---

## 5. API сервиса

### 5.1. Эндпоинты

| Метод | Эндпоинт | Назначение |
|---|---|---|
| `POST` | `/api/v1/docs/ingest` | Индексация технического документа |
| `POST` | `/api/v1/chat/ask` | Диалоговый RAG-запрос с возвратом источников |
| `GET` | `/api/v1/chat/history/{session_id}` | История переписки по сессии |
| `GET` | `/api/v1/docs` | Каталог проиндексированных документов |
| `GET` | `/api/v1/metrics` | Метрики запросов и отказов от галлюцинаций |
| `GET` | `/api/v1/health` | Проверка работоспособности сервиса |

### 5.2. Пример запроса и ответа

**Запрос (`POST /api/v1/chat/ask`):**
```json
{
  "query": "Какой алгоритм подписи и TTL у JWT токенов?",
  "session_id": "demo-session-1",
  "top_k": 2,
  "strategy": "hybrid_rrf"
}
```

**Ответ (`200 OK`):**
```json
{
  "session_id": "demo-session-1",
  "query": "Какой алгоритм подписи и TTL у JWT токенов?",
  "answer": "По найденной технической документации:\n• Сервис auth-gateway выпускает JWT access-токены (TTL 15 минут) с подписью RS256. [Источник: Auth & Kafka Platform Guide (v/auth-gateway), раздел «Аутентификация», chunk #0]",
  "grounded": true,
  "sources": [
    {
      "doc_id": "doc-k8s-01",
      "doc_title": "Auth & Kafka Platform Guide",
      "service_name": "auth-gateway",
      "section_title": "Аутентификация",
      "chunk_index": 0,
      "similarity_score": 0.2517
    }
  ],
  "strategy_used": "hybrid_rrf",
  "history_turns": 2
}
```

---

## 6. Применённые паттерны проектирования

1. **Facade (`patterns/facade.py`):** `TechDocsAssistantFacade` скрывает взаимодействие чанкера, эмбеддера, векторного адаптера, истории диалога и LLM за двумя методами `ingest_document()` и `ask()`.
2. **Pipeline (`patterns/pipeline.py`):** `DocIngestionPipeline` выполняет сохранение в MinIO -> разбиение по заголовкам -> векторизацию -> upsert в индекс -> событие Kafka.
3. **Strategy (`patterns/strategy.py`):** `BM25KeywordStrategy`, `DenseVectorStrategy`, `HybridRRFStrategy`.
4. **Adapter (`patterns/adapter.py`):** `QdrantPgVectorFallbackAdapter`, `GroundedTechLLMAdapter`, `MinIODocAdapter`.
5. **Repository (`patterns/repository.py`):** `IDocRepository` / `InMemoryDocRepository` для хранения каталога документов и истории диалоговых сессий.

---

## 7. Модуль LLM / RAG

- **Чанкинг (`rag/chunker.py`):** `HeadingAwareChunker` разбивает документ по Markdown-заголовкам (`# / ## / ###`) на фрагменты до 90 слов с перекрытием 20 слов.
- **Эмбеддинги (`rag/embedder.py`):** `TechEmbeddingEngine` строит 384D L2-нормализованные векторы методом signed feature hashing с расширением двуязычных технических синонимов (`auth/jwt/токен`, `kafka/брокер/dlq`, `retry/повтор`).
- **Бенчмарк качества (`rag/evaluate_rag.py`, 4 документа, 10 перефразированных запросов, 3 out-of-scope вопроса):**

| Метрика | Baseline (`BM25 Keyword`) | `Dense Vector 384D` | `Hybrid RRF` |
|---|:---:|:---:|:---:|
| **Hit@1** | 0.8000 | **0.8000** | 0.7000 |
| **Hit@3** | 0.8000 | 0.9000 | **1.0000** |
| **Hit@5** | 0.9000 | **1.0000** | **1.0000** |
| **MRR** | 0.8200 | **0.8750** | 0.8333 |
| **NDCG@5** | 0.8387 | **0.9062** | 0.8762 |

- **Контроль галлюцинаций:** на 3 нецелевых вопросах достигнут **Hallucination Refusal Rate = 1.0000 (100%)**.

![Сравнение стратегий поиска RAG](reports/figures/rag_benchmark.png)

### Разделы RL / Video-CV (N/A)
- **RL и Video/CV** не применяются, так как задача относится к текстовому семантическому поиску (NLP/RAG).

---

## 8. Надёжность и Docker-развертывание

```bash
cd projects/Tyutereva_Lilya/3_llm-assistent-po-tekhnicheskoy
pip install -r requirements.txt
python -m rag.evaluate_rag
python -m pytest tests/test_tech_rag.py -v
docker compose up -d --build
```

---

## 9. Тестирование и демонстрация

- **Тесты (`pytest`):** **5 passed in 0.95s** (health, сохранение Markdown-заголовков при чанкинге, семантическая близость RU/EN векторов, сквозной диалоговый RAG с историей сессии и цитатами, блокировка галлюцинаций на нецелевом вопросе).

![Работающие Docker-контейнеры (API, Qdrant, pgvector, MinIO/RustFS, Kafka, Zookeeper)](reports/figures/screenshot_containers.png)

![Swagger UI (OpenAPI) RAG-ассистента](reports/figures/screenshot_swagger.png)

![Запрос индексации технической документации и health-check в Docker](reports/figures/screenshot_api_1.png)

![RAG-запрос с цитированием источников, блокировка галлюцинаций и метрики](reports/figures/screenshot_api_2.png)

![Прогон автотестов pytest внутри контейнера](reports/figures/screenshot_tests.png)

## 10. Выводы

- Реализованы все 5 паттернов (`Facade`, `Adapter`, `Strategy`, `Repository`, `Pipeline`), обеспечен 100% отказ от галлюцинаций и 100% `Hit@3` в гибридном режиме.
