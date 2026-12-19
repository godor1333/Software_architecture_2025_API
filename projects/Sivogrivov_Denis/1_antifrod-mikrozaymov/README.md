# Антифрод микрозаймов
Учебный проект. Сивогривов Денис. Только синтетические данные. Система направляет подозрительные заявки на ручную проверку; NO_FLAG не означает одобрение займа, REVIEW — не отказ.

## Запуск полного стека
Установите Docker Desktop (Compose v2), откройте терминал в этой папке.
```sh
docker compose up --build -d
docker compose ps
docker compose logs -f scoring analytics
```
После запуска API: http://localhost:8000/docs ; экран: http://localhost:8000/dashboard . В Swagger для защищённых запросов укажите заголовок `X-API-Key: demo-key`. При изменении ключа задайте его и для demo. Для запуска с хоста нужен Python 3.11+:
```sh
python -m app.demo
```
Или внутри контейнера:
```sh
docker compose exec api python -m app.demo
```
Kafka: `docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic loan.decisions.v1 --from-beginning`.
Остановка: `docker compose down` (данные сохраняются в volumes; `-v` удаляет их).

## Локальный режим без инфраструктуры
```sh
python -m venv .venv
# Windows: .venv\Scripts\activate ; Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m app.train
python -m pytest -q
python -m uvicorn app.api:app --port 8000
```
В другом терминале `python -m app.demo`. Локальный режим синхронный, in-memory, данные исчезают при остановке. Полный режим асинхронный: POST 202, GET 404 до готовности, затем 200. Повтор с тем же ID и теми же данными возвращает сохранённый результат, конфликт после сохранения — 409; до сохранения конфликтующее событие будет отправлено в DLQ.

## Реализация
- `app/core.py`: Strategy, Chain of Responsibility, Repository, Circuit Breaker, feature service, валидация.
- `app/infra.py`: адаптеры PostgreSQL, Redis, Kafka и ClickHouse.
- `app/api.py`: FastAPI + HTML dashboard; `app/worker.py`: scoring/analytics consumer.
- `app/train.py`: воспроизводимый генератор, обучение baseline и CatBoost, подбор порога на validation, метрики на test.
- `artifacts/`: обученная модель, датасет, метрики и фактический журнал локальных тестов.
- `sql/`: схемы БД; `compose.yaml`: инфраструктура.

## Ограничения
Сервис принимает агрегированные признаки, полученные от доверенной upstream-системы: сырые телефоны, устройства, анкеты не хранятся. Реальный расчёт окон по истории и идентификация связей вне MVP. Redis — необязательный кэш снимка, а не источник истории. PostgreSQL сохраняет первый обработанный результат; поток at-least-once, повторные события аналитики дедуплицируются по ID при чтении. PostgreSQL retention не автоматизирован. Kafka одноузловой; учебные пароли, нет TLS/ACL. Docker и внешние сервисы в среде подготовки недоступны; полный стек и demo в Docker необходимо проверить на машине с Docker. Реальные данные и пригодность к эксплуатации не проверялись.
