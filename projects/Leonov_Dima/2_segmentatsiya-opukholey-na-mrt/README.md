# TumorSeg — сегментация опухолей на МРТ

Проект №2 курса «Архитектура ПО» · Леонов Дмитрий

Приём МРТ-исследований (NIfTI или DICOM-серия), сегментация опухоли MONAI U-Net, расчёт объёма в мл, хранение исходников и масок в S3, очередь задач в PostgreSQL с параллельными воркерами, визуализация срезов с маской.

**Стек:** Python · PyTorch · MONAI (U-Net) · NIfTI/DICOM · S3 (SeaweedFS, клиент MinIO) · FastAPI · PostgreSQL · Docker

**Отчёт:** [`report/Отчет_Проект2_Сегментация_опухолей_МРТ_Леонов.pdf`](report/Отчет_Проект2_Сегментация_опухолей_МРТ_Леонов.pdf) (и .docx) — все 15 пунктов шаблона: требования, C4-диаграммы, Kafka, схема хранилищ, API, паттерны, Docker, тесты, ML-метрики, выводы.

## Архитектура

![C4 Container](docs/img/c4_container.png)

**Паттерны:** Pipeline (`tumorseg/preprocess.py`), Adapter (`io.py`), Strategy (`models.py`), Repository (`storage.py`), Facade (`facade.py`)

## Запуск

```bash
docker compose up -d --build
docker compose ps
python -m services.make_samples samples/
curl -F file=@samples/case_1.nii.gz -H 'X-API-Token: dev-token' 'localhost:8000/v1/studies?sync=true'
docker compose --profile test run --rm tests
# Swagger: http://localhost:8000/docs  (заголовок X-API-Token: dev-token)
```

Без Docker (хранилища и Kafka заменяются реализациями в памяти):

```bash
pip install -r requirements.txt
python -m pytest -v tests
uvicorn services.api:app --reload
python -m tumorseg.train        # переобучение модели и пересчёт метрик (models/metrics.json, графики в docs/img)
```

## Результаты (данные — синтетические, см. раздел 13 отчёта)

| Модель | Dice | IoU | Ошибка объёма, мл (медиана) |
|---|---|---|---|
| U-Net (MONAI) | 0.876 | 0.783 | 1.05 |
| Порог (baseline) | 0.431 | 0.288 | 5.67 |
