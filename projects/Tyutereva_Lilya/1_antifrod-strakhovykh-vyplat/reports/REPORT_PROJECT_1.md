# Отчёт по проекту №1: Антифрод страховых выплат

**Студент:** Лиля Тютерева  
**Дисциплина:** Архитектура программного обеспечения  
**Стек технологий:** Python 3.12, FastAPI, Apache Kafka, LightGBM / HistGradientBoosting, NetworkX, PostgreSQL, ClickHouse, Docker / Docker Compose  

---

## 1. Постановка задачи

### 1.1. Проблема и цель
Страховые компании несут существенные убытки от мошенничества при урегулировании убытков (инсценированные ДТП, завышенные сметы ремонта, подача заявок сразу после оформления полиса, а также скоординированные мошеннические группы, использующие общие телефоны, банковские реквизиты, СТО и VIN-номера).  
**Цель проекта** — разработать масштабируемый микросервис выявления подозрительных страховых случаев в потоке заявок с объединением графового анализа связей (NetworkX) и ML-скоринга (градиентный бустинг), а также API для службы безопасности (СИБ).

### 1.2. Требования и ограничения
- Латентность синхронного скоринга заявки (p99): `< 25 мс`.
- Обязательная проверка связности сущностей (клиент, объект/VIN, телефон, счёт, СТО) для выявления организованных групп.
- Прозрачность вердикта для следователя СИБ (сработавшие правила + ego-graph связей).
- Автономная работоспособность сервиса при временной недоступности брокера или СУБД.

### 1.3. Пользователи и сценарии
1. **Система урегулирования убытков:** отправляет новую заявку на скоринг и получает решение (`APPROVED`, `MANUAL_REVIEW`, `REJECTED_FRAUD`).
2. **Следователь СИБ (Investigator):** просматривает ленту алертов `/api/v1/investigator/alerts` и исследует граф связей по `/api/v1/claims/{claim_id}/graph`.
3. **ML-инженер / Аналитик:** анализирует метрики фрода и переключает стратегию скоринга (`/api/v1/strategy`).

### 1.4. Входные и выходные данные
- **Входные данные (`InsuranceClaimEvent`):** `claim_id`, `policy_id`, `client_id`, `object_id` (VIN), `phone`, `bank_account`, `repair_shop_id`, `insurance_type`, `claim_amount_rub`, `policy_coverage_rub`, `policy_age_days`, `incident_hour`, `is_weekend`, `has_police_report`, `prior_claims_90d`.
- **Выходные данные (`ClaimEvaluationResult`):** `is_fraud`, `fraud_score` (0..1), `decision`, `primary_reason`, `matched_rules`, `graph_features`, `processing_time_ms`.

---

## 2. Архитектура системы

### 2.1. C4 Диаграмма контейнеров (Mermaid)

```mermaid
graph TD
    Portal(["Клиентский портал / CRM"]) -->|"POST /api/v1/claims/evaluate"| API["FastAPI Claims Antifraud API"]
    Portal -->|"События заявок"| KafkaRaw[("Kafka: claims.raw")]

    subgraph Boundary["Insurance Antifraud Boundary"]
        API -->|"1. Построение и анализ связей"| GraphSvc["NetworkX FraudNetworkGraph"]
        API -->|"2. Фильтрация и скоринг"| Chain["Chain of Responsibility + Strategy"]
        Chain -->|"3. ML Инференс"| MLScorer["LightGBM / HistGB Scorer"]
        API -->|"4. Обогащённое событие"| KafkaEnr[("Kafka: claims.graph_enriched")]
        API -->|"5. Реактивное оповещение"| Observer["ClaimEventSubject"]
        Observer -->|"Алерты СИБ"| KafkaAlerts[("Kafka: claims.fraud_alerts")]
        Observer -->|"Аудит транзакций"| CH[("ClickHouse: insurance_analytics")]
        API -->|"Дела расследований"| PG[("PostgreSQL: claims_db")]
    end

    Investigator(["Следователь СИБ"]) -->|"GET /investigator/alerts & /graph"| API
```

### 2.2. Границы ответственности сервисов
- **FastAPI Claims Antifraud API (`api/main.py`):** точка входа REST API, оркестрация цепочки проверок и переключение стратегий.
- **Graph Feature Service (`graph/fraud_network.py`):** поддержание графа сущностей в NetworkX, вычисление компонент связности и степени общих атрибутов.
- **ML Scoring (`ml/feature_pipeline.py`, `ml/scorer.py`):** извлечение 13 табличных + графовых признаков и инференс модели бустинга.
- **Investigator API & Observers (`patterns/observer.py`):** публикация инцидентов и метрик в Kafka и аналитические БД.

### 2.3. Точки отказа
- Недоступность Kafka / ClickHouse / PostgreSQL компенсируется локальными потокобезопасными адаптерами и `InMemoryClaimRepository`.
- Ранние обработчики цепочки отсекают дубликаты и превышения лимита полиса до вызова ML-модели.

---

## 3. Kafka / Streaming архитектура

| Топик | Partitions | Replication | Формат | Назначение |
|---|:---:|:---:|:---:|---|
| `claims.raw` | 8 | 3 | JSON | Сырой поток страховых заявок |
| `claims.graph_enriched` | 8 | 3 | JSON | Заявки, обогащённые графовыми признаками NetworkX |
| `claims.fraud_alerts` | 4 | 3 | JSON | Критические алерты для следователей СИБ |
| `claims.dlq` | 2 | 3 | JSON + Error | Dead Letter Queue для невалидных сообщений |

- **Consumer groups:** `insurance-graph-enrichment-workers`, `insurance-ml-scoring-workers`, `siu-investigator-notifier`.
- **Порядок обработки:** партиционирование по `claim_id` / `client_id`; повторные попытки с exponential backoff и сброс битых сообщений в `claims.dlq`.

---

## 4. Хранилища данных

- **PostgreSQL 16 (`claims_db`):** транзакционное хранение статусов заявок, полисов и карточек расследований СИБ (ACID, внешние ключи).
- **ClickHouse 23.8 (`insurance_analytics`):** колоночное хранение всех скоринговых событий для быстрой агрегации fraud-rate и задержек (retention 180 дней).

```sql
CREATE TABLE IF NOT EXISTS insurance_analytics.claims_decisions (
    claim_id String,
    policy_id String,
    client_id String,
    decision Enum8('APPROVED' = 1, 'MANUAL_REVIEW' = 2, 'REJECTED_FRAUD' = 3),
    fraud_score Float32,
    graph_risk_score Float32,
    processing_time_ms Float32,
    evaluated_at DateTime64(3, 'UTC')
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(evaluated_at)
ORDER BY (decision, evaluated_at, claim_id)
TTL evaluated_at + INTERVAL 180 DAY;
```

---

## 5. API сервиса

| Метод | Эндпоинт | Назначение |
|---|---|---|
| `POST` | `/api/v1/claims/evaluate` | Синхронная оценка одной страховой заявки |
| `POST` | `/api/v1/claims/batch` | Пакетная проверка массива заявок |
| `GET` | `/api/v1/claims/{claim_id}/graph` | Граф связей (ego-graph радиуса 2) для расследования |
| `GET` | `/api/v1/investigator/alerts` | Лента алертов СИБ |
| `GET` | `/api/v1/metrics` | Метрики сервиса и графа NetworkX |
| `POST` | `/api/v1/strategy` | Переключение стратегии (`hybrid`, `ml_only`, `rules_only`) |
| `GET` | `/api/v1/health` | Состояние сервиса и число узлов/рёбер графа |

**Пример запроса (`POST /api/v1/claims/evaluate`):**
```json
{
  "claim_id": "CLM-RING-008",
  "policy_id": "POL-1008",
  "client_id": "CLT-RING-8",
  "object_id": "XW8ZZZ5NZMG004321",
  "phone": "+7-999-555-01-99",
  "bank_account": "40817810900000123456",
  "repair_shop_id": "sto_dubious_77",
  "claim_amount_rub": 500000.0,
  "policy_coverage_rub": 500000.0,
  "policy_age_days": 9,
  "incident_hour": 2,
  "is_weekend": true,
  "has_police_report": false,
  "prior_claims_90d": 2
}
```

**Пример ответа:**
```json
{
  "claim_id": "CLM-RING-008",
  "is_fraud": true,
  "fraud_score": 1.0,
  "decision": "REJECTED_FRAUD",
  "primary_reason": "Гибридный графовый+ML скор 1.00 превысил порог блокировки",
  "matched_rules": ["HYBRID_FRAUD_NEIGHBOR_BOOST", "HYBRID_EARLY_HIGH_CLAIM"]
}
```

---

## 6. Применённые паттерны проектирования

1. **Chain of Responsibility (`patterns/chain_of_responsibility.py`):** поэтапная фильтрация заявки `DuplicateClaimHandler -> PolicyLimitHandler -> FraudRingGraphHandler -> ScoringStrategyHandler` с ранним выходом при очевидном нарушении.
2. **Strategy (`patterns/strategy.py`):** взаимозаменяемые алгоритмы скоринга `RuleBasedStrategy`, `MLOnlyStrategy`, `HybridGraphMLStrategy`.
3. **Repository (`patterns/repository.py`):** интерфейс `IClaimRepository` и потокобезопасная реализация `InMemoryClaimRepository`, изолирующая бизнес-логику от СУБД.
4. **Adapter (`patterns/adapter.py`):** адаптеры `ClickHouseAnalyticsAdapter`, `PostgreSQLClaimsAdapter`, `KafkaTopicAdapter` с автономными локальными буферами.
5. **Observer (`patterns/observer.py`):** `ClaimEventSubject` уведомляет `SIUInvestigatorObserver` и `ClickHouseAuditObserver` при завершении оценки каждой заявки.

---

## 7. Модуль машинного обучения и графового анализа

- **Датасет:** 16 000 синтетических страховых заявок (`fraud_share = 13.37%`), включающих 4 типа мошеннических сценариев (`fraud_ring`, `staged_accident`, `early_inflated`, `stealth_fraud`) и 13 признаков (табличные + NetworkX графовые метрики).
- **Baseline vs Основная модель:**

| Метрика | Baseline (`LogisticRegression`) | Основная модель (`HistGradientBoosting` / LightGBM) | Изменение |
|---|:---:|:---:|:---:|
| **ROC-AUC** | 0.9909 | **0.9947** | +0.0038 |
| **PR-AUC** | 0.9623 | **0.9748** | +0.0125 |
| **Recall** | 0.8617 | **0.9439** | **+8.22%** |
| **F1-Score** | 0.9030 | 0.8867 | баланс в пользу Recall |
| **Precision** | 0.9486 | 0.8361 | — |

- **Матрица ошибок основной модели (4 000 тестовых заявок):** `TN = 3366`, `FP = 99`, `FN = 30`, `TP = 505`.
- **Ограничения:** при холодном старте графа связи по новым телефонам/VIN накапливаются постепенно; требуется периодическое переобучение при смене схем фрода.

![ROC и PR кривые](reports/figures/roc_pr_curves.png)

### Разделы RL / LLM-RAG / Video-CV (N/A)
- **RL, LLM/RAG, Video/CV:** не применяются в проекте №1, так как задача решается таблично-графовой бинарной классификацией с жёстким лимитом времени ответа.

---

## 8. Надёжность и Docker-развертывание

- **Идемпотентность:** `DuplicateClaimHandler` проверяет повторный `claim_id` и не искажает граф повторной регистрацией.
- **Fallback:** локальные буферы адаптеров обеспечивают отказоустойчивость без поднятия внешних брокеров.
- **Запуск:**
```bash
cd projects/Tyutereva_Lilya/1_antifrod-strakhovykh-vyplat
pip install -r requirements.txt
python -m ml.train_model
python -m streaming.mock_stream
python -m pytest tests/test_insurance_antifraud.py -v
docker compose up -d --build
```

---

## 9. Тестирование и демонстрация

- **Автоматические тесты (`pytest`):** **7 passed in 5.22s** (health, превышение лимита полиса, дубликат заявки, выявление мошеннического кольца в NetworkX + ego-graph API, одобрение легитимной заявки, batch + investigator alerts, переключение стратегии и метрики).
- **Симуляция потока `streaming/mock_stream.py`:** обработано **25** заявок, выявлено **8** фрод-заявок (**32.0%**), средняя задержка **6.00 мс**, граф NetworkX вырос до **118 узлов и 125 рёбер**, сформировано **8 алертов СИБ**.

![Работающие Docker-контейнеры и логи сервиса](reports/figures/screenshot_containers.png)

![Swagger UI (OpenAPI) сервиса антифрода](reports/figures/screenshot_swagger.png)

![Живые HTTP-запросы к API в Docker-контейнере](reports/figures/screenshot_api.png)

![Прогон автотестов pytest](reports/figures/screenshot_tests.png)

---

## 10. Выводы

1. Реализован сервис антифрода страховых выплат с комбинацией графового анализа NetworkX и градиентного бустинга (`ROC-AUC = 0.9947`, `Recall = 0.9439`, прирост полноты **+8.22%** относительно baseline).
2. Внедрены все 5 требуемых паттернов: `Chain of Responsibility`, `Strategy`, `Repository`, `Adapter`, `Observer`.
3. Подготовлены конфигурации Docker Compose, скрипты обучения, симуляции потока и unit/integration-тесты (`7/7 PASSED`).
