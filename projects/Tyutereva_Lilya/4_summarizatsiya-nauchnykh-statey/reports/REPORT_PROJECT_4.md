# Отчёт по проекту №4: Суммаризация научных статей

**Студент:** Лиля Тютерева  
**Дисциплина:** Архитектура программного обеспечения  
**Стек технологий:** Python 3.12, Apache Kafka, Hugging Face / TextRank, Elasticsearch, PostgreSQL, FastAPI, Docker / Docker Compose  

---

## 1. Постановка задачи

### 1.1. Проблема и цель
Исследователи сталкиваются с огромным потоком препринтов из открытых источников (`arXiv`, `Semantic Scholar`, `PubMed`), при этом одна и та же статья часто появляется на нескольких площадках с незначительными изменениями заголовка или аннотации.  
**Цель проекта** — разработать конвейер сбора, двухуровневой дедупликации и автоматической структурированной суммаризации научных статей с индексацией в Elasticsearch.

### 1.2. Входные и выходные данные
- **Входные данные (`RawPaperInput`):** `paper_id`, `source`, `external_id`, `title`, `authors`, `year`, `category`, `abstract`, `full_text`.
- **Выходные данные (`ProcessedPaper`):** `content_hash`, статус дубля `is_duplicate` и ссылка на оригинал `duplicate_of`, структурированная аннотация `StructuredAnnotation` (`problem`, `methodology`, `key_results`, `limitations`, `tldr`, `keywords`, `compression_ratio`).

---

## 2. Архитектура системы

### 2.1. C4 Диаграмма контейнеров (Mermaid)

```mermaid
graph TD
    Sources(["Open Sources: arXiv / PubMed"]) -->|"Сбор метаданных"| API["FastAPI Paper Summarizer API"]

    subgraph Boundary["Scientific Summarization Boundary"]
        API -->|"Producer"| Queue[("Kafka / ProducerConsumerBroker")]
        Queue -->|"Worker Pool"| Pipe["PaperSummarizationPipeline"]
        Pipe -->|"1. Exact SHA-256 + Jaccard"| Dedup["PaperDeduplicator"]
        Pipe -->|"2. TextRank / HF Strategy"| Sum["Structured Summarizer"]
        Pipe -->|"3. Ошибки"| DLQ[("Kafka: papers.dlq")]
        Pipe -->|"4. Индексация"| ES[("Elasticsearch: scientific_papers")]
        Pipe -->|"5. Аудит хэшей"| PG[("PostgreSQL: papers_db")]
    end

    Researcher(["Исследователь"]) -->|"GET /api/v1/papers/search"| API
```

---

## 3. Kafka / Streaming архитектура

| Топик | Partitions | Replication | Формат | Назначение |
|---|:---:|:---:|:---:|---|
| `papers.raw` | 6 | 3 | JSON | Сырые статьи от скраперов открытых источников |
| `papers.deduplicated` | 4 | 3 | JSON | Уникальные статьи после фильтрации дублей |
| `papers.summarized` | 4 | 3 | JSON | Готовые структурированные аннотации |
| `papers.dlq` | 2 | 3 | JSON + Error | Пустые или повреждённые записи (DLQ) |

В коде поток моделируется многопоточным брокером `ProducerConsumerBroker` (`patterns/producer_consumer.py`) с очередью задач и отправкой некорректных записей в DLQ.

---

## 4. Хранилища данных

- **Elasticsearch 8.11 (`scientific_papers`):** полнотекстовый поиск по заголовкам, категориям и сгенерированным TL;DR.
- **PostgreSQL 16 (`papers_db`):** хранение канонических SHA-256 хэшей и аудита дедупликации.

```sql
CREATE TABLE IF NOT EXISTS papers_audit (
    paper_id VARCHAR(64) PRIMARY KEY,
    content_hash CHAR(16) NOT NULL,
    is_duplicate BOOLEAN NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_papers_hash ON papers_audit (content_hash);
```

---

## 5. API сервиса

### 5.1. Эндпоинты

| Метод | Эндпоинт | Назначение |
|---|---|---|
| `POST` | `/api/v1/papers/ingest` | Обработка и суммаризация одной статьи |
| `POST` | `/api/v1/papers/batch` | Пакетная асинхронная обработка через Producer–Consumer и DLQ |
| `POST` | `/api/v1/papers/harvest` | Сбор статей через адаптер открытых источников |
| `GET` | `/api/v1/papers/search` | Поиск аннотаций в Elasticsearch |
| `GET` | `/api/v1/analytics` | Сводная аналитика (уникальные, дубли, DLQ, compression ratio) |
| `POST` | `/api/v1/strategy` | Переключение стратегии (`textrank_structured`, `lead_baseline`, `hf_bart`) |
| `GET` | `/api/v1/health` | Состояние сервиса |

### 5.2. Пример запроса и ответа

**Запрос (`POST /api/v1/papers/ingest`):**
```json
{
  "paper_id": "arxiv-2501-01",
  "source": "arXiv",
  "title": "Graph Neural Networks for Insurance Fraud",
  "authors": ["L. Tyutereva"],
  "category": "cs.LG",
  "abstract": "Fraud rings cause losses. We propose a GNN with LightGBM scoring.",
  "full_text": "Fraud rings are a major problem. We propose a heterogeneous graph model with gradient boosting. Experiments achieve 0.99 ROC-AUC. Latency under burst traffic is a limitation."
}
```

**Ответ (`200 OK`):**
```json
{
  "paper_id": "arxiv-2501-01",
  "is_duplicate": false,
  "content_hash": "883201fd03b364c9",
  "annotation": {
    "problem": "Fraud rings are a major problem.",
    "methodology": "We propose a heterogeneous graph model with gradient boosting.",
    "key_results": "Experiments achieve 0.99 ROC-AUC.",
    "limitations": "Latency under burst traffic is a limitation.",
    "compression_ratio": 0.595
  },
  "strategy_used": "TextRankStructuredStrategy"
}
```

---

## 6. Применённые паттерны проектирования

1. **Pipeline (`patterns/pipeline.py`):** `PaperSummarizationPipeline` связывает нормализацию, дедупликацию, суммаризацию, запись в PostgreSQL и индексацию в Elasticsearch.
2. **Producer–Consumer (`patterns/producer_consumer.py`):** `ProducerConsumerBroker` с очередью `queue.Queue`, пулом рабочих потоков и изоляцией сбоев в DLQ.
3. **Strategy (`patterns/strategy.py`):** `LeadBaselineStrategy`, `TextRankStructuredStrategy`, `HuggingFaceBartStrategy`.
4. **Adapter (`patterns/adapter.py`):** `OpenSourceArxivAdapter`, `ElasticsearchIndexAdapter`, `PostgreSQLPapersAdapter`.
5. **Repository (`patterns/repository.py`):** `IPaperRepository` / `InMemoryPaperRepository`.

---

## 7. Модуль NLP: дедупликация и суммаризация

- **Дедупликация (`nlp/deduplicator.py`):**
  1. Точный уровень — SHA-256 от нормализованных заголовка и аннотации.
  2. Нечёткий уровень — сходство Жаккара по 3-граммам слов (`threshold = 0.80`) для выявления перепечаток и обновлённых версий препринтов.
- **Суммаризация (`nlp/summarizer.py`):** графовый алгоритм TextRank (`NetworkX PageRank` по матрице TF-IDF косинусного сходства предложений) + семантическая классификация предложений по 4 слотам (`problem`, `methodology`, `key_results`, `limitations`).
- **Результаты бенчмарка (`nlp/evaluate_nlp.py`):**

| Метрика | Baseline (`Lead-3`) | Основная модель (`TextRank Structured`) | Прирост |
|---|:---:|:---:|:---:|
| **ROUGE-1** | 0.3095 | **0.6574** | **+0.3479** |
| **ROUGE-2** | 0.1226 | **0.5792** | **+0.4566** |
| **ROUGE-L** | 0.2927 | **0.5853** | **+0.2926** |
| **Compression Ratio** | 0.261 | 0.584 | более полное покрытие слотов |
| **Deduplication Accuracy** | — | **1.0000 (100%)** | точные + near-дубли |

![Сравнение ROUGE метрик](reports/figures/rouge_comparison.png)

### Разделы RL / Video-CV (N/A)
- **RL и Video/CV** не применяются, так как задача сфокусирована на обработке и сжатии научных текстов (NLP).

---

## 8. Надёжность, Docker, тестирование и выводы

```bash
cd projects/Tyutereva_Lilya/4_summarizatsiya-nauchnykh-statey
pip install -r requirements.txt
python -m nlp.evaluate_nlp
python -m pytest tests/test_paper_summarizer.py -v
docker compose up -d --build
```

- **Тесты (`pytest`):** **5 passed in 5.03s** (health, точная и near-дедупликация, пакетный Producer–Consumer с 1 уникальной статьёй, 1 дублем и 1 ошибкой в DLQ, структурированная аннотация + поиск в Elasticsearch, сбор из открытых источников и переключение стратегии).

![Работающие Docker-контейнеры (API, Kafka, Zookeeper, PostgreSQL)](reports/figures/screenshot_containers.png)

![Swagger UI (OpenAPI) сервиса суммаризации](reports/figures/screenshot_swagger.png)

![Запросы пакетной дедупликации и структурированной суммаризации (часть 1)](reports/figures/screenshot_api_1.png)

![Запросы поиска в Elasticsearch и сводной аналитики в Docker (часть 2)](reports/figures/screenshot_api_2.png)

![Прогон автотестов pytest внутри контейнера](reports/figures/screenshot_tests.png)

- **Итог:** достигнут двукратный рост ROUGE-1 (**0.6574** против **0.3095** у Lead-3) при **100%** точности фильтрации дубликатов и полной реализации всех 5 паттернов.
