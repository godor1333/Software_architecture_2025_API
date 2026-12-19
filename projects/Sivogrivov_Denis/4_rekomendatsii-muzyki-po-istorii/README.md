# Рекомендации музыки по истории прослушивания

Сбор событий прослушивания, построение профилей взаимодействий, ранжирование непроигранных треков методом ALS и выдача рекомендаций через HTTP API. В проект включены воспроизводимые тестовые данные, модель популярности и аналитический экран.

**Студент:** Сивогривов Д.Е.  
**Группа:** МА 26 ПМ

## 1. Запуск в Windows

1. Распаковать архив. Открыть Docker Desktop и дождаться запуска Engine.
2. В Проводнике открыть папку `4_rekomendatsii-muzyki-po-istorii`, где лежит `docker-compose.yml`.
3. В адресной строке Проводника набрать `powershell` и нажать Enter.
4. Выполнить последовательно:

```powershell
docker compose up -d --build
docker compose ps -a
```

Первая сборка загружает образы и зависимости. Сервис `topics` завершится с Exit 0: это штатная одноразовая инициализация. Остальные сервисы должны работать. API доступен только на локальном компьютере.

- Аналитический экран: http://localhost:8000/
- Swagger UI: http://localhost:8000/docs
- Health: http://localhost:8000/health

Если порт 8000 уже занят предыдущим проектом, остановить тот проект из его папки командой `docker compose down` (без удаления томов). Для диагностики:
```powershell
docker compose logs --tail=80 api recommender feature
docker compose logs --tail=80 kafka topics postgres redis
```

## 2. Демонстрация

* В Swagger открыть GET /health → Try it out → Execute. Ожидается HTTP 200.
* GET /recommendations/{user_id}: user_id = 1, k = 10, algorithm = als.
* Повторить с algorithm = popularity и сравнить выдачу.
* В POST /events вставить тело (можно выбрать новый UUID или удалить event_id и event_time для первой отправки; для повтора использовать те же значения):
```json
{"event_id":"e514b1b8-3df0-4410-8ca1-aed515ccc001","user_id":1,"track_id":30,"listened_sec":100,"event_time":"2026-12-16T12:00:00Z"}
```
* 202 означает принятие в Kafka. Через несколько секунд открыть GET /history/1 и /recommendations/1: трек 30 должен появиться в истории и отсутствовать в подборке.
* Открыть аналитический экран и отправить событие через форму.
* Проверить топики:
```powershell
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --describe --all-groups
```
* Проверить события PostgreSQL:
```powershell
docker compose exec postgres psql -U music -d music -c "SELECT count(*) FROM listening_events;"
```
* Сквозной автоматизированный сценарий с настоящими сервисами (PowerShell, нужны Python 3 и работающий стек):
```powershell
py scripts/smoke.py
```
* Модульные и локальные интеграционные тесты в контейнере:
```powershell
docker compose exec api python -m unittest discover -s tests -v
```
* Повторное обучение и оценка модели: `docker compose exec api python -m app.evaluate`.

## 3. Архитектура
```
HTTP client → FastAPI API → Kafka music.listens.v1
                          → feature consumer → PostgreSQL (events + aggregates)
                          → Kafka music.features.v1
                          → recommender consumer → ALS model (in memory)
HTTP client → FastAPI API → recommender HTTP → Redis cache / model
                         → PostgreSQL (history, catalog, analytics)
failed event → music.dlq.v1
```
События сериализуются в JSON, ключ — user_id. Kafka содержит 3 партиции каждого топика. Группы: music-feature-v1, music-recommender-v1. PostgreSQL хранит журнал с уникальным event_id и агрегаты. Рекомендатель при уведомлении перечитывает согласованный снимок, строит матрицу событий и атомарно заменяет модель; версия изолирует кэш. На старте загружается снимок независимо от Kafka. События доставляются at-least-once; запись идемпотентна.

## 4. Модель и данные
Встроенный каталог: 180 условных треков 6 жанров, 120 пользователей, 3 000 уникальных взаимодействий (25 на пользователя); фиксированный seed=42. Веса: доля длительности, взаимодействия короче 30% исключаются из обучения. Ранжирование: weighted implicit-feedback ALS (16 факторов, 12 итераций, alpha=20, lambda=0.3); fallback — популярность. Прослушанные позиции исключаются. По умолчанию NumPy-реализация обеспечивает воспроизводимость оценки; предусмотрен альтернативный backend библиотеки implicit (установлен в образе). Для него создать `.env` из `.env.example`, изменить `MODEL_BACKEND=implicit` и выполнить `docker compose up -d --force-recreate`. Оценка в файле artifacts/evaluation.json относится только к NumPy, а не к альтернативному backend.

Split: 22 первых события пользователя в train, 3 последних в test (2640/360). Precision@10 ALS 0.1267, Recall@10 0.4222, NDCG@10 0.2783; popularity 0.0092/0.0306/0.0220. Синтетические данные с жанровыми предпочтениями, поэтому показатели не отражают качество на реальных слушателях.

## 5. Конфигурация
`POSTGRES_PASSWORD` (локально по умолчанию music), `MODEL_BACKEND` (numpy/implicit), `DATABASE_URL`, `KAFKA_BOOTSTRAP`, `REDIS_URL`, `RECOMMENDER_URL`. Системные адреса заданы в compose. Для развертывания вне локального компьютера нужны секреты, аутентификация и TLS.

```powershell
docker compose down
```
Останавливает проект, сохраняет именованные тома. Команда `docker compose down -v` удаляет данные PostgreSQL и Kafka; использовать только при осознанном сбросе.

## 6. Файлы
- app/ — API, обработчик событий, хранилище, модель, UI, оценка.
- sql/ — схема и данные первого запуска.
- tests/ — 21 тест (unittest).
- scripts/ — генератор исходных данных и сквозной smoke-тест.
- artifacts/ — результаты измерений и диаграммы.
- REPORT.md, REPORT.docx, REPORT.pdf — отчёт.

21 автоматическая проверка с подменами Kafka/PostgreSQL/Redis успешно выполнена в контейнере за 1,437 с; отдельно успешно выполнен сквозной Compose-сценарий. Фактические результаты и скриншоты — в artifacts/demonstration/ и приложении А отчёта. Задачи CV, RL и LLM/RAG не входят в постановку проекта: ALS решает задачу коллаборативной фильтрации без них.

В `artifacts/openapi.json` сохранена спецификация HTTP API, а в `artifacts/sample_recommendations.json` — результат локального вызова API для пользователя 1 на синтетических данных. Для воспроизведения диаграмм после установки requirements-dev.txt выполнить `python -m scripts.figures`.

## 7. Результаты демонстрации (16.12.2026)

При первом запуске recommender не успел перейти в healthy, API не запустился. После появления HTTP 200 в журнале recommender команда `docker compose up -d` успешно завершила запуск без повторной сборки. Проверены HTTP 200, приём события HTTP 202, сохранение в истории, Redis cache hit, панель статистики (3001 событие) и smoke-тест с повтором UUID.
