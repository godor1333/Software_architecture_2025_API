# Антифрод платежей в интернет-магазине (PayGuard)

**Отчёт по проекту №1** · Проектный практикум · 2026

- **Выполнил:** Леонов Дмитрий
- **Папка проекта:** projects/Leonov_Dima/1_antifrod-platezhey-v-internet-magazine

Также: PDF и Word-версии отчёта в папке [`report/`](report/).

> **Проверка 11.12.2026.** Выполнены реальные HTTP-запросы к запущенному FastAPI и сохранённой модели XGBoost. В [разделе 16](#16-проверенный-запуск-и-инференс) приведены входы, ответы, условия проверки и команды воспроизведения. Полный Docker Compose в этой проверке не запускался.

## Содержание

- [1. Цель и проблема проекта](#1-цель-и-проблема-проекта)
- [2. Требования и ограничения](#2-требования-и-ограничения)
- [3. Входные и выходные данные](#3-входные-и-выходные-данные)
- [4. Архитектура (C4)](#4-архитектура-c4)
- [5. Микросервисы и границы ответственности](#5-микросервисы-и-границы-ответственности)
- [6. Kafka: топики, producers/consumers, формат](#6-kafka-топики-producersconsumers-формат)
- [7. Хранилища: схема и индексы](#7-хранилища-схема-и-индексы)
- [8. API с примерами](#8-api-с-примерами)
- [9. Паттерны проектирования](#9-паттерны-проектирования)
- [10. Docker и запуск](#10-docker-и-запуск)
- [11. Тестирование и результаты](#11-тестирование-и-результаты)
- [12. Скриншоты работы](#12-скриншоты-работы)
- [13. ML: данные, модель, метрики, baseline](#13-ml-данные-модель-метрики-baseline)
- [14. RL](#14-rl)
- [15. Выводы и распределение работы](#15-выводы-и-распределение-работы)
- [16. Проверенный запуск и инференс](#16-проверенный-запуск-и-инференс)

## 1. Цель и проблема проекта

Интернет-магазин теряет деньги на мошеннических платежах: оплата украденной картой, card testing (серия мелких платежей для проверки карт), захват аккаунта. Каждая такая операция оборачивается чарджбэком — возвратом денег банку-эмитенту, штрафом и потерей товара. Блокировать «всё подозрительное» нельзя: ложные отказы отпугивают честных покупателей.

**Цель** — система PayGuard, которая за десятки миллисекунд до авторизации платежа оценивает риск транзакции по сумме, времени, устройству, IP и истории покупок пользователя, применяет систему правил и ML-модель и возвращает решение approve / review / block с объяснением; все решения накапливаются в аналитическом хранилище для дашборда и расследований.

Папка проекта в ветке PR: <https://github.com/limon12314/Software_architecture_2025_API/tree/leonov-1/projects/Leonov_Dima/1_antifrod-platezhey-v-internet-magazine>

## 2. Требования и ограничения

- **Функциональные**: синхронный скоринг (`POST /v1/score`) и асинхронный приём через Kafka; онлайн-признаки по истории пользователя; правила (чёрные списки, скорость платежей, лимит суммы) + модель; решение с причинами; алерты по подозрительным операциям; аналитика решений.
- **Нефункциональные**: задержка скоринга < 50 мс (целевой показатель; контрольные замеры от 11.12.2026 приведены в разделе 16); горизонтальное масштабирование воркеров; at-least-once без дублей в аналитике; при отказе модели сервис продолжает работать на правилах (Circuit Breaker).
- **Ограничения**: реальные платёжные данные содержат ПДн и закрыты, поэтому для обучения и демонстрации используется генератор транзакций с несколькими сценариями мошенничества (раздел 13). Код не зависит от источника данных.

## 3. Входные и выходные данные

*Листинг 1 — Вход — транзакция (JSON, Kafka transactions.incoming / REST)*

```
{
 "tx_id": "a1b2c3d4e5f60718",
 "user_id": "U00042",
 "ts": "2026-11-01T03:10:00",
 "amount": 89990.0,
 "currency": "RUB",
 "merchant_category": "electronics",
 "payment_method": "card",
 "device_id": "X771203",
 "ip": "185.12.4.9",
 "ip_country": "NG",
 "billing_country": "RU"
}
```

Выход — решение (`transactions.scored`, `fraud.alerts`, ответ API): score (вероятность мошенничества), decision, decided_by (какое звено цепочки приняло решение), модель, список причин, задержка. Пример ответа — на рис. 3.

## 4. Архитектура (C4)

![C4 Level 1 — контекст системы](docs/img/c4_context.png)

*Рисунок 1 — C4 Level 1 — контекст системы*

![C4 Level 2 — контейнеры](docs/img/c4_container.png)

*Рисунок 2 — C4 Level 2 — контейнеры*

Компоненты сервиса скоринга (C4 Level 3): `features` (онлайн-признаки из UserState), `chain` (цепочка правил и модели), `strategies` (XGBoost / правила), `resilience` (Circuit Breaker), `storage` (Redis feature store, ClickHouse sink), `service.ScoringService` — общий код для API и воркера.

## 5. Микросервисы и границы ответственности

*Таблица 1 — Микросервисы и границы ответственности*

| Сервис | Ответственность | Масштабирование |
|---|---|---|
| payguard-api | Синхронный скоринг для шлюза, приём транзакций в Kafka, выдача решений и сводок | uvicorn --workers 2, реплики за балансировщиком |
| scorer | Consumer transactions.incoming: признаки (Redis) → цепочка → transactions.scored, fraud.alerts | 2 реплики в группе tx-scorer, до 6 (по числу партиций) |
| sink | Consumer transactions.scored: пакетная запись решений в ClickHouse | 1 реплика, батч на каждый poll() |
| Redis | Онлайн-состояние пользователя user:{id} (TTL 90 дней) | — |
| ClickHouse | Аналитика решений: tx_decisions, почасовые агрегаты | — |
| Grafana | Дашборд по ClickHouse | — |

## 6. Kafka: топики, producers/consumers, формат

*Таблица 2 — Kafka: топики, producers/consumers, формат*

| Топик | Партиции / ключ | Producer | Consumer group |
|---|---|---|---|
| transactions.incoming | 6 / user_id | api, replay | tx-scorer (scorer ×2) |
| transactions.scored | 6 / user_id | scorer | analytics-sink (sink) |
| fraud.alerts | 3 / user_id | scorer, api | внешние системы (кейс-менеджмент) |
| *.dlq | 1 | любой consumer | разбор вручную |

Ключ user_id выбран потому, что признаки пользователя (скорость платежей, новые устройства) зависят от порядка его транзакций: все платежи пользователя попадают в одну партицию и обрабатываются последовательно одним consumer'ом.

- **Порядок**: ключ сообщения определяет партицию, поэтому события одной сущности обрабатываются строго по порядку одним consumer'ом группы; разные сущности — параллельно.
- **At-least-once**: `enable_auto_commit=False`, offset коммитится после успешной обработки батча; при падении воркера сообщения перечитываются.
- **Идемпотентность**: повторная доставка не создаёт дублей (upsert / перезапись по естественному ключу).
- **Retries и DLQ**: обработчик повторяется до 3 раз с экспоненциальной паузой, затем сообщение с текстом ошибки уходит в `<topic>.dlq` и не блокирует партицию.
- **Producer**: `acks=all`, `retries=5`, `linger_ms=5`; топики создаёт init-контейнер `kafka-init` с явным числом партиций и retention (автосоздание выключено).
- **Граница проверки**: scorer → sink, DLQ и повторная доставка проверены тестом с брокером в памяти. Распределение партиций между отдельными процессами и запись в реальный Redis в прогоне 11.12.2026 не проверялись.

## 7. Хранилища: схема и индексы

*Листинг 2 — ClickHouse (sql/clickhouse.sql), фрагмент*

```
CREATE TABLE IF NOT EXISTS tx_decisions
(
    tx_id             String,
    user_id           String,
    ts                DateTime,
    amount            Float64,
    merchant_category LowCardinality(String),
    ip_country        LowCardinality(String),
    device_id         String,
    score             Float32,
    decision          LowCardinality(String),
    decided_by        LowCardinality(String),
    model             LowCardinality(String),
    reasons           String,
    inserted_at       DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(inserted_at)
PARTITION BY toYYYYMM(ts)
ORDER BY (tx_id)
```

- **ClickHouse** выбран для аналитики: колоночное хранение, быстрые агрегации по миллионам решений (доли блокировок, суммы по странам, топ пользователей) и сжатие. `ReplacingMergeTree` по tx_id делает повторную доставку из Kafka безопасной; `PARTITION BY toYYYYMM(ts)` и TTL 2 года упрощают хранение; материализованное представление `decisions_hourly_mv` считает почасовые агрегаты при вставке.
- **Redis** — feature store: ключ `user:{id}` (JSON с агрегатами: число и сумма платежей, последние устройства и страны, платежи за последний час), TTL 90 дней, политика вытеснения allkeys-lru. Чтение и запись — O(1), около 0,2 мс.

## 8. API с примерами

*Таблица 3 — API с примерами*

| Метод | Путь | Описание |
|---|---|---|
| POST | /v1/score | синхронный скоринг (решение до авторизации) |
| POST | /v1/transactions | асинхронно, 202 + публикация в Kafka |
| GET | /v1/transactions/{tx_id} | решение из ClickHouse |
| GET | /v1/stats | сводка решений |
| GET | /health | статус, модель, состояние Circuit Breaker |

Фактический ответ работающего Swagger UI и URL запроса показаны в разделе 12; исходный JSON сохранён в `docs/evidence/readback.json`.

## 9. Паттерны проектирования

*Таблица 4 — Паттерны проектирования*

| Паттерн | Где | Зачем |
|---|---|---|
| Chain of Responsibility | payguard/chain.py | Blocklist → Velocity → AmountLimit → Model → Decision: дешёвые правила отсекают очевидное до модели; новое правило — новое звено |
| Strategy | payguard/strategies.py | XGBoost и правила за одним интерфейсом score(); выбор через SCORING_STRATEGY |
| Repository | payguard/storage.py | FeatureStore (Redis / память), DecisionSink (ClickHouse / память) — бизнес-логика не знает о хранилищах, тесты без инфраструктуры |
| Circuit Breaker | payguard/resilience.py | при 5 ошибках модели подряд вызовы идут в fallback (правила) 30 с, затем пробный вызов |
| Producer–Consumer | services/workers.py | API и replay производят транзакции, scorer и sink потребляют их независимо через Kafka |

*Листинг 3 — Chain of Responsibility: сборка цепочки*

```
def build_chain(strategy: ScoringStrategy, blocklist: BlocklistHandler | None = None, block: float = 0.85,
                review: float = 0.5) -> Handler:
    head = blocklist or BlocklistHandler()
    head.then(VelocityHandler()).then(AmountLimitHandler()).then(ModelHandler(strategy)).then(DecisionHandler(block, review))
    return head
```

*Листинг 4 — Circuit Breaker вокруг модели (ModelHandler)*

```
class ModelHandler(Handler):
    """Скоринг моделью через Circuit Breaker; при сбоях модели — fallback на правила."""

    def __init__(self, strategy: ScoringStrategy, breaker: CircuitBreaker | None = None) -> None:
        super().__init__()
        self.strategy, self.fallback = strategy, RulesStrategy()
        self.breaker = breaker or CircuitBreaker("model", failure_threshold=5, reset_timeout=30)

    def process(self, ctx):
        used = {"name": self.strategy.name}

        def fb(f):
            used["name"] = "rules(fallback)"
            return self.fallback.score(f)

        ctx.score = self.breaker.call(self.strategy.score, ctx.features, fallback=fb)
        ctx.model = used["name"]
```

## 10. Docker и запуск

*Таблица 5 — Сервисы docker-compose*

| Сервис | Назначение |
|---|---|
| kafka, kafka-init | брокер (KRaft) и создание топиков |
| redis, clickhouse | feature store и аналитика (схема из sql/clickhouse.sql) |
| api | FastAPI :8000 |
| scorer ×2, sink | Kafka-воркеры |
| grafana | :3000, дашборд по ClickHouse (provisioning) |
| replay (profile demo) | поток 20 000 синтетических транзакций |
| tests (profile test) | pytest в контейнере |

Все прикладные сервисы собираются из одного Dockerfile (python:3.11-slim) и различаются командой запуска; конфигурация — через переменные окружения (секция `x-app`). Healthcheck'и и `depends_on: condition` задают порядок старта: сначала Kafka и хранилища, затем init-контейнеры, затем приложения.

*Листинг 5 — Запуск*

```
docker compose up -d --build          # весь стек
docker compose ps                     # статусы и healthcheck
docker compose --profile test run --rm tests   # тесты в контейнере
docker compose --profile demo run --rm replay   # демо-поток в Kafka
open http://localhost:3000                      # Grafana
open http://localhost:8000/docs       # Swagger UI (токен: X-API-Token: dev-token)
docker compose down -v                # остановить и удалить данные
```

## 11. Тестирование и результаты

16 тестов (pytest): признаки (новое устройство, страна, окно скорости), каждое звено цепочки и пороги решений, Circuit Breaker (открытие, fallback, восстановление), отказ модели → правила, сравнение модели на мошеннической и нормальной транзакции, интеграционный тест конвейера через брокер с семантикой Kafka (scorer → sink, DLQ для битого сообщения, нулевой lag, идемпотентность записи при повторном чтении), тест API (401, 422, sync/async).

Проверка 11.12.2026: **16 passed**, один DeprecationWarning из Starlette/AnyIO. [Полный журнал pytest](docs/evidence/tests.txt).

## 12. Скриншоты работы

![Ответ Swagger UI: сохранённое решение XGBoost](docs/img/live_response.png)

*Рисунок 3 — Реальный GET /v1/transactions/evidence-suspicious, HTTP 200: ранее вычисленный риск 0.9994, решение block. Полный снимок операции: docs/img/live_inference.png.*

## 13. ML: данные, модель, метрики, baseline

Ниже приведены сохранённые результаты обучения из `models/metrics.json`. Во время проверки 11.12.2026 модель не переобучалась; качество на тестовом наборе заново не измерялось.

**Датасет.** Генератор `payguard/datagen.py`: 2000 пользователей с привычными устройствами, страной, временем покупок и средним чеком; 80 000 транзакций, доля мошеннических 3.6%. Сценарии: кража карты (крупная сумма, новое устройство, чужая страна — но не всегда: часть через прокси или с заражённого устройства жертвы), card testing (серия мелких платежей), захват аккаунта (ночью, новое устройство), «дружественное» мошенничество (почти неотличимо от нормы). 10% легитимных платежей «аномальны» (поездки, новый телефон) — это источник ложных срабатываний правил.

**Preprocessing и признаки.** 16 онлайн-признаков считаются последовательно во времени тем же кодом, что и в проде (`build_features` + `UserState`), поэтому нет расхождения train/serving: log-сумма и отношение к среднему чеку, час и ночь, новое устройство, новая страна IP, несовпадение страны IP и карты, число платежей за 10 минут, секунды с прошлого платежа, сумма за час, категория и способ оплаты. Разбиение по времени: первые 70% — обучение, последние 30% — тест.

*Таблица 6 — Качество на тесте*

| Модель | ROC-AUC | PR-AUC | Recall при FPR 1% |
|---|---|---|---|
| rules (baseline) | 0.885 | 0.195 | 7.0% |
| logreg (baseline) | 0.956 | 0.671 | 55.2% |
| xgboost | 0.988 | 0.865 | 80.2% |

XGBoost (early stopping, 150 деревьев) выигрывает у обоих baseline: при доле ложных тревог 1% ловит 80.2% мошенничества против 55.2% у логистической регрессии и 7.0% у правил. При пороге 0.5: precision 71.3%, recall 80.4%. Полнота по сценариям: stolen_card — 62.6%, card_testing — 99.3%, account_takeover — 69.7%, friendly_fraud — 25.9%.

![PR- и ROC-кривые моделей](docs/img/pr_roc.png)

*Рисунок 4 — PR- и ROC-кривые моделей*

![Важность признаков XGBoost](docs/img/feature_importance.png)

*Рисунок 5 — Важность признаков XGBoost*

**Ограничения.** Данные синтетические, поэтому абсолютные значения метрик — оценка подхода, а не обещание для боевого трафика. «Дружественное» мошенничество почти не ловится ни одной моделью: его признаки не отличаются от нормы, нужны данные о чарджбэках. На реальных данных модель нужно периодически переобучать (дрейф схем мошенничества) и калибровать пороги по стоимости ошибок.

## 14. RL

Не применяется: задача — классификация с учителем.

## 15. Выводы и распределение работы

- Реализован потоковый антифрод из API и двух Kafka-воркеров с feature store в Redis и аналитикой в ClickHouse; стек описан в docker-compose вместе с Grafana.
- XGBoost даёт PR-AUC 0.865 против 0.195 у правил; правила при этом остаются в цепочке как быстрый первый эшелон и как fallback при отказе модели.
- Применены паттерны Chain of Responsibility, Strategy, Repository, Circuit Breaker, Producer–Consumer.
- Развитие: графовые признаки (общие устройства и карты у разных аккаунтов), обучение на реальных чарджбэках, мониторинг дрейфа.

*Таблица 7 — Распределение работы (проект выполнен индивидуально)*

| Работа | Исполнитель |
|---|---|
| Постановка задачи, требования, архитектура (C4) | Леонов Дмитрий |
| Микросервисы, Kafka, хранилища | Леонов Дмитрий |
| Данные, модели, обучение и оценка | Леонов Дмитрий |
| API, Docker, тесты, отчёт | Леонов Дмитрий |

## 16. Проверенный запуск и инференс

11.12.2026 запущен штатный FastAPI `services.api:app` на `http://127.0.0.1:18201`. `GET /health` вернул HTTP 200, `model: xgboost`, `model_breaker: closed`. Модель загружена из `models/xgb_fraud.json`; её SHA-256 и фактические версии библиотек записаны в [run_manifest.json](docs/evidence/run_manifest.json).

### Условия и границы проверки

Использованы штатные адаптеры `InMemoryFeatureStore`, `InMemorySink` и брокер в памяти. Redis, ClickHouse, внешний Kafka, Grafana и полный Docker Compose не запускались. Синхронный путь проверен через настоящий HTTP-сервер; отдельный тест проверяет работу scorer → sink и DLQ на брокере в памяти. При перезапуске процесса локальные данные исчезают.

Python 3.12.14; FastAPI 0.115.5; Uvicorn 0.32.1; XGBoost 2.1.3; NumPy 2.1.3; scikit-learn 1.5.2. Полный список ключевых версий берётся из файла манифеста. Это функциональный контроль на синтетических примерах, а не новый замер качества или нагрузки.

### От входных данных к решению

Сначала через `POST /v1/score` переданы 20 исторических платежей одного пользователя: по 2500 RUB, обычное устройство D1 и страна RU. Затем отправлены две контрольные операции. История нужна для вычисления отклонения суммы, нового устройства и новой страны IP.

| Операция | Вход | Фактический ответ XGBoost |
|---|---|---|
| Обычная | 2500 RUB, 14:00, устройство D1, IP RU, food | score 0.0053; approve; decided_by=model |
| Подозрительная | 60000 RUB, 03:00, новое устройство X1, IP NG, electronics | score 0.9994; block; decided_by=model |

Вторая операция содержит причины: «новое устройство», «IP из новой страны», «ночное время», «сумма в 24.0 раза выше средней». Обе прошли через XGBoost; fallback на правила не применялся. Задержки внутри `ScoringService` составили 3.83 и 3.56 мс соответственно. Эти две величины не являются нагрузочным тестом или сетевой задержкой.

Затем `GET /v1/transactions/evidence-suspicious` вернул то же решение, что и POST. `GET /v1/stats` показал 21 одобренную и одну заблокированную операцию. Запрос без токена дал HTTP 401; отрицательная сумма — HTTP 422.

Исходные материалы:

- [20 исторических запросов](docs/evidence/history_requests.json).
- [Обычная операция — вход](docs/evidence/normal_request.json) и [ответ](docs/evidence/normal_response.json).
- [Подозрительная операция — вход](docs/evidence/suspicious_request.json) и [ответ](docs/evidence/suspicious_response.json).
- [Полная последовательность запросов и ответов](docs/evidence/http_trace.json), [повторное чтение](docs/evidence/readback.json), [сводка](docs/evidence/stats.json).
- [Состояние сервиса](docs/evidence/health.json), [результаты 16 тестов](docs/evidence/tests.txt), [полный снимок Swagger](docs/img/live_inference.png).

### Как повторить

В отдельном Python-окружении установить `requirements.txt`. Запускать команды из корня проекта. Для этого демонстрационного режима переменные `REDIS_URL`, `CLICKHOUSE_URL`, `KAFKA_BOOTSTRAP` должны быть не заданы; используется демонстрационный токен `dev-token`.

```bash
python -m pip install -r requirements.txt
python -m uvicorn services.api:app --host 127.0.0.1 --port 18201
```

Во втором терминале:

```bash
python scripts/capture_evidence.py
python -m pytest -q tests
```

Скрипт сохраняет новые JSON в `docs/evidence/` и проверяет, что используется именно XGBoost, что получено 22 решения и что повторное чтение совпало с результатом скоринга. Для повторного прогона сначала перезапустить API, чтобы очистить историю. Скриншот можно получить через `http://127.0.0.1:18201/docs`: GET `/v1/transactions/{tx_id}`, значение `evidence-suspicious`, заголовок `X-API-Token: dev-token`, кнопка Execute.
