# TumorSeg — сегментация опухолей на МРТ

Проект №2 курса «Архитектура ПО» · Леонов Дмитрий

**Отчёт:** [Markdown — REPORT.md](REPORT.md) · [PDF](report/Отчет_Проект2_Сегментация_опухолей_МРТ_Леонов.pdf) · [DOCX](report/Отчет_Проект2_Сегментация_опухолей_МРТ_Леонов.docx).

**Проверка 11.12.2026:** [реальный запуск и инференс, раздел 16](REPORT.md#16-проверенный-запуск-и-инференс) · [входные файлы, HTTP-ответы и протоколы](docs/evidence/) · [манифест с версиями и SHA-256](docs/evidence/manifest.json).

Локальный API обработал синтетический NIfTI через сохранённую MONAI U-Net: Dice **0.94268** на одном демонстрационном объёме. Пройдено **13 тестов**. В этой проверке использованы файловое хранилище и метаданные в памяти; полный Docker Compose со PostgreSQL/S3 не запускался.

Приём МРТ-исследований (NIfTI или DICOM-серия), сегментация опухоли MONAI U-Net, расчёт объёма в мл, хранение исходников и масок в S3, очередь задач в PostgreSQL с параллельными воркерами, визуализация срезов с маской.

**Стек:** Python · PyTorch · MONAI (U-Net) · NIfTI/DICOM · S3 (SeaweedFS, клиент MinIO) · FastAPI · PostgreSQL · Docker

В отчёте: требования, C4-диаграммы, очередь задач PostgreSQL, схема хранилищ, API, паттерны, Docker, тесты, ML-метрики и отдельный раздел с проверенным инференсом.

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

Без Docker (объекты сохраняются на локальный диск, метаданные и очередь — в памяти):

```bash
python -m pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
python -m pytest -v tests
uvicorn services.api:app --reload
python -m tumorseg.train        # переобучение модели и пересчёт метрик (models/metrics.json, графики в docs/img)
```

Для полного демонстрационного сценария HTTP загрузки, сегментации и получения результата выполните из папки проекта:

```bash
python scripts/capture_evidence.py
```

Скрипт сам запускает Uvicorn на `127.0.0.1:18202`, загружает файл с seed `7001`, сохраняет ответ, NIfTI-маску, PNG-превью и измеренные метрики в `docs/evidence/`, затем останавливает сервис. Для скриншотов Swagger требуются Node.js, Playwright и Chromium/Edge; параметры указаны в [скрипте](scripts/capture_evidence.py) и разделе 16 отчёта.

## Результаты (данные — синтетические, см. раздел 13 отчёта)

Таблица ниже содержит сохранённую оценку из [`models/metrics.json`](models/metrics.json). Обучение и полная оценка на 30 объёмах 11.12.2026 не повторялись. Новая демонстрация на одном объёме приведена отдельно в разделе 16 отчёта.

| Модель | Dice | IoU | Ошибка объёма, мл (медиана) |
|---|---|---|---|
| U-Net (MONAI) | 0.876 | 0.783 | 1.05 |
| Порог (baseline) | 0.431 | 0.288 | 5.67 |
