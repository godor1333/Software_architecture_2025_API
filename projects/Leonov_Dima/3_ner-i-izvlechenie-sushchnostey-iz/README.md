# NewsNER — извлечение сущностей из новостей

Проект №3 курса «Архитектура ПО» · Леонов Дмитрий

Потоковый NLP-конвейер: статьи из Kafka → NER (PER, ORG, LOC, EVENT) ансамблем словаря и spaCy (опционально HF BERT) → связывание с базой знаний и между статьями → PostgreSQL (сущности, упоминания, граф совместной встречаемости) и Elasticsearch (поиск), детектор «всплесков» упоминаний.

**Стек:** Python · Kafka · Hugging Face · spaCy · Elasticsearch · PostgreSQL · FastAPI · Docker

**Отчёт:** [`report/Отчет_Проект3_NER_новости_Леонов.pdf`](report/Отчет_Проект3_NER_новости_Леонов.pdf) (и .docx) — все 15 пунктов шаблона: требования, C4-диаграммы, Kafka, схема хранилищ, API, паттерны, Docker, тесты, ML-метрики, выводы.

## Архитектура

![C4 Container](docs/img/c4_container.png)

**Паттерны:** Pipeline (`newsner/pipeline.py`), Strategy (`ner.py`), Adapter (`kafka_io.py`, `storage.py`), Repository (`storage.py`), Observer (`pipeline.py`)

## Запуск

```bash
docker compose up -d --build
docker compose ps
docker compose --profile demo run --rm replay   # 500 статей
docker compose --profile test run --rm tests
# Swagger: http://localhost:8000/docs  (заголовок X-API-Token: dev-token)
```

Без Docker (хранилища и Kafka заменяются реализациями в памяти):

```bash
pip install -r requirements.txt
python -m pytest -v tests
uvicorn services.api:app --reload
python -m newsner.train        # переобучение модели и пересчёт метрик (models/metrics.json, графики в docs/img)
```

## Результаты (данные — синтетические, см. раздел 13 отчёта)

| Модель | PER | ORG | LOC | EVENT | micro-F1 |
|---|---|---|---|---|---|
| spaCy ru_core_news_sm (baseline) | 0.920 | 0.728 | 0.938 | 0.000 | 0.788 |
| словарь (gazetteer) | 0.187 | 1.000 | 1.000 | 1.000 | 0.846 |
| HF BERT | 0.097 | 0.535 | 0.631 | 0.476 | 0.424 |
| ансамбль: словарь + HF BERT | 0.127 | 0.736 | 0.829 | 0.536 | 0.570 |
| ансамбль: словарь + spaCy | 1.000 | 0.988 | 1.000 | 1.000 | 0.996 |
