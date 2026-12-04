# ChatGuard — токсичность в игровых чатах

Проект №4 курса «Архитектура ПО» · Леонов Дмитрий

Модерация потока сообщений игроков: снятие обфускации, флуд-контроль, блок-лист ссылок, мульти-лейбл классификатор (оскорбление, угроза, спам), политика с эскалацией и действия модерации с отменой по апелляции; журнал в PostgreSQL, поиск в Elasticsearch, состояние игроков в Redis.

**Стек:** Python · Kafka · Hugging Face · FastAPI · Redis · Elasticsearch · PostgreSQL · Docker

**Отчёт:** [`report/Отчет_Проект4_Токсичность_в_чатах_Леонов.pdf`](report/Отчет_Проект4_Токсичность_в_чатах_Леонов.pdf) (и .docx) — все 15 пунктов шаблона: требования, C4-диаграммы, Kafka, схема хранилищ, API, паттерны, Docker, тесты, ML-метрики, выводы.

## Архитектура

![C4 Container](docs/img/c4_container.png)

**Паттерны:** Chain of Responsibility (`chatguard/chain.py`), Strategy (`classifiers.py`), Observer (`service.py`), Repository (`storage.py`), Command (`commands.py`)

## Запуск

```bash
docker compose up -d --build
docker compose ps
docker compose --profile demo run --rm replay   # 3000 сообщений
docker compose --profile test run --rm tests
# Swagger: http://localhost:8000/docs  (заголовок X-API-Token: dev-token)
```

Без Docker (хранилища и Kafka заменяются реализациями в памяти):

```bash
pip install -r requirements.txt
python -m pytest -v tests
uvicorn services.api:app --reload
python -m chatguard.train        # переобучение модели и пересчёт метрик (models/metrics.json, графики в docs/img)
```

## Результаты (данные — синтетические, см. раздел 13 отчёта)

| Модель | Тест | F1 insult | F1 threat | F1 spam |
|---|---|---|---|---|
| TF-IDF + LogReg (baseline) | знакомая лексика | 1.000 | 1.000 | 1.000 |
| HF BERT | знакомая лексика | 0.997 | 0.994 | 1.000 |
| TF-IDF + LogReg (baseline) | новая лексика (OOD) | 0.339 | 0.027 | 1.000 |
| HF BERT | новая лексика (OOD) | 0.403 | 0.214 | 0.000 |
