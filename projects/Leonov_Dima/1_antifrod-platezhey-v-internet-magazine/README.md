# PayGuard — антифрод платежей в интернет-магазине

Проект №1 курса «Архитектура ПО» · Леонов Дмитрий

Скоринг транзакций в реальном времени: признаки по истории пользователя (Redis), цепочка правил (чёрные списки, скорость платежей, лимит суммы) и модель XGBoost с Circuit Breaker, решение approve / review / block с причинами, аналитика решений в ClickHouse и дашборд Grafana.

**Стек:** Python · Kafka · XGBoost · Redis · ClickHouse · FastAPI · Grafana · Docker

**Отчёт:** [`report/Отчет_Проект1_Антифрод_платежей_Леонов.pdf`](report/Отчет_Проект1_Антифрод_платежей_Леонов.pdf) (и .docx) — все 15 пунктов шаблона: требования, C4-диаграммы, Kafka, схема хранилищ, API, паттерны, Docker, тесты, ML-метрики, выводы.

## Архитектура

![C4 Container](docs/img/c4_container.png)

**Паттерны:** Chain of Responsibility (`payguard/chain.py`), Strategy (`strategies.py`), Repository (`storage.py`), Circuit Breaker (`resilience.py`), Producer–Consumer (`services/workers.py`)

## Запуск

```bash
docker compose up -d --build
docker compose ps
docker compose --profile demo run --rm replay   # поток 20 000 транзакций
open http://localhost:3000                      # Grafana
docker compose --profile test run --rm tests
# Swagger: http://localhost:8000/docs  (заголовок X-API-Token: dev-token)
```

Без Docker (хранилища и Kafka заменяются реализациями в памяти):

```bash
pip install -r requirements.txt
python -m pytest -v tests
uvicorn services.api:app --reload
python -m payguard.train        # переобучение модели и пересчёт метрик (models/metrics.json, графики в docs/img)
```

## Результаты (данные — синтетические, см. раздел 13 отчёта)

| Модель | ROC-AUC | PR-AUC | Recall при FPR 1% |
|---|---|---|---|
| rules (baseline) | 0.885 | 0.195 | 7.0% |
| logreg (baseline) | 0.956 | 0.671 | 55.2% |
| xgboost | 0.988 | 0.865 | 80.2% |
