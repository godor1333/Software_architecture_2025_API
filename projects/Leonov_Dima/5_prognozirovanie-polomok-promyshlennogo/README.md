# MachineWatch — прогнозирование поломок оборудования

Проект №5 курса «Архитектура ПО» · Леонов Дмитрий

Телеметрия станков (температура, вибрация, нагрузка, обороты, ток) через Kafka → TimescaleDB и окна признаков → XGBoost-прогноз отказа в ближайшие 24 ч → тревоги с гистерезисом и причинами, вебхук через Circuit Breaker, дашборд Grafana.

**Стек:** Python · Kafka · scikit-learn / XGBoost · TimescaleDB · FastAPI · Grafana · Docker

**Отчёт:** [`report/Отчет_Проект5_Прогноз_поломок_Леонов.pdf`](report/Отчет_Проект5_Прогноз_поломок_Леонов.pdf) (и .docx) — все 15 пунктов шаблона: требования, C4-диаграммы, Kafka, схема хранилищ, API, паттерны, Docker, тесты, ML-метрики, выводы.

## Архитектура

![C4 Container](docs/img/c4_container.png)

**Паттерны:** Observer (`machinewatch/alerting.py`), Strategy (`models.py`), Repository (`storage.py`), Pipeline (`features.py`, `service.py`), Circuit Breaker (`resilience.py`)

## Запуск

```bash
docker compose up -d --build
docker compose ps
docker compose --profile demo run --rm simulator   # 20 станков, 5 суток
open http://localhost:3000                         # Grafana
docker compose --profile test run --rm tests
# Swagger: http://localhost:8000/docs  (заголовок X-API-Token: dev-token)
```

Без Docker (хранилища и Kafka заменяются реализациями в памяти):

```bash
pip install -r requirements.txt
python -m pytest -v tests
uvicorn services.api:app --reload
python -m machinewatch.train        # переобучение модели и пересчёт метрик (models/metrics.json, графики в docs/img)
```

## Результаты (данные — синтетические, см. раздел 13 отчёта)

| Модель | PR-AUC | Отказы предсказаны | Упреждение (медиана) |
|---|---|---|---|
| порог по вибрации (baseline) | 0.646 | 69% из 62 | 9.9 ч |
| логистическая регрессия (baseline) | 0.713 | 55% из 62 | 11.0 ч |
| XGBoost | 0.710 | 74% из 62 | 12.5 ч |
