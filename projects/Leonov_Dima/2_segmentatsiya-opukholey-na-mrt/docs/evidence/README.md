# Доказательства запуска TumorSeg — 11.12.2026

Реальный локальный Uvicorn/FastAPI, CPU, сохранённая MONAI U-Net. Синтетический NIfTI seed 7001 загружен по HTTP, результат и маска получены обратно по API.

- [Манифест: модель, версии, хеши, результат, Dice/IoU](manifest.json).
- [Журнал HTTP-запросов и файлов ответов](http_trace.json), [лог сервера](server.log).
- [Вход NIfTI](input_seed_7001.nii.gz), [эталонная маска](ground_truth_seed_7001.nii.gz).
- [Ответ загрузки](upload_response.json), [получение результата](study_response.json), [health](health.json).
- [Предсказанная NIfTI-маска](predicted_mask.nii.gz), [PNG, возвращённый API](api_preview.png).
- [Результат 13 тестов](tests.txt).
- [Реальный Swagger — полный метод](../img/service_swagger_result.png), [читаемая область ответа](../img/service_swagger_response_body.png), [health](../img/service_swagger_health.png).
- [Метаданные браузерной съёмки](browser_capture.json), [текст фактического ответа Swagger](swagger_response.txt).

Воспроизведение: `python scripts/capture_evidence.py` из корня проекта после установки зависимостей. Браузерные параметры и пошаговое описание — [раздел 16 отчёта](../../REPORT.md#16-проверенный-запуск-и-инференс).

Ограничения: один синтетический объём; метаданные в памяти и объектные файлы на диске. Полный Docker Compose, PostgreSQL/S3, клинические данные и переобучение в этом запуске не проверялись.
