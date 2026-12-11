# Сегментация опухолей на МРТ (TumorSeg)

**Отчёт по проекту №2** · Проектный практикум · 2026

- **Выполнил:** Леонов Дмитрий
- **Папка проекта:** projects/Leonov_Dima/2_segmentatsiya-opukholey-na-mrt

Также: PDF и Word-версии отчёта в папке [`report/`](report/).

> **Проверка 11.12.2026.** Выполнен реальный локальный запуск FastAPI/Uvicorn и инференс сохранённой MONAI U-Net: загрузка NIfTI → сегментация → JSON-результат → NIfTI-маска → PNG-превью. Пройдено 13 тестов. В [разделе 16](#16-проверенный-запуск-и-инференс) находятся вход, измерения, реальные скриншоты Swagger и ссылки на исходные HTTP-ответы. Полный Docker Compose, PostgreSQL и S3 в этой проверке не запускались.

## Содержание

- [1. Цель и проблема проекта](#1-цель-и-проблема-проекта)
- [2. Требования и ограничения](#2-требования-и-ограничения)
- [3. Входные и выходные данные](#3-входные-и-выходные-данные)
- [4. Архитектура (C4)](#4-архитектура-c4)
- [5. Микросервисы и границы ответственности](#5-микросервисы-и-границы-ответственности)
- [6. Обмен между сервисами (вместо Kafka)](#6-обмен-между-сервисами-вместо-kafka)
- [7. Схема БД и индексы](#7-схема-бд-и-индексы)
- [8. API с примерами](#8-api-с-примерами)
- [9. Паттерны проектирования](#9-паттерны-проектирования)
- [10. Docker и запуск](#10-docker-и-запуск)
- [11. Тестирование и результаты](#11-тестирование-и-результаты)
- [12–13. ML: данные, модель, метрики](#1213-ml-данные-модель-метрики)
- [14. RL](#14-rl)
- [15. Выводы и распределение работы](#15-выводы-и-распределение-работы)
- [16. Проверенный запуск и инференс](#16-проверенный-запуск-и-инференс)

## 1. Цель и проблема проекта

**Цель** — учебный сервис TumorSeg, который принимает объём в формате NIfTI или DICOM-серию, запускает модель сегментации, рассчитывает объём выделенной области в миллилитрах, хранит исходники и маски и отдаёт визуализацию срезов с наложенной маской. В проекте используются синтетические МРТ-фантомы с известной разметкой; работа на реальных исследованиях не проверена.

Папка проекта в ветке PR: <https://github.com/limon12314/Software_architecture_2025_API/tree/leonov-2/projects/Leonov_Dima/2_segmentatsiya-opukholey-na-mrt>.

## 2. Требования и ограничения

- **Функциональные**: загрузка .nii/.nii.gz и zip-архива DICOM-серии; асинхронная обработка очередью (и синхронный режим для небольших исследований); маска в NIfTI, объём опухоли (мл), PNG-визуализация любого среза; список исследований; псевдонимизированный идентификатор пациента вместо ФИО.
- **Нефункциональные**: обработка исследования < 1 с на CPU; несколько воркеров без двойной обработки одной задачи; сохранность исходников (объектное хранилище); устойчивость к «зависшим» воркерам (задача возвращается в очередь).
- **Ограничения**: открытые медицинские датасеты (BraTS) требуют регистрации и лицензии, поэтому модель обучена на синтетических МРТ-фантомах (раздел 13). Сервис не является медицинским изделием: результат — подсказка врачу, а не диагноз.

## 3. Входные и выходные данные

*Таблица 1 — Входные и выходные данные*

|  | Формат | Содержимое |
|---|---|---|
| Вход | NIfTI (.nii, .nii.gz) | 3D-объём, шаг вокселя из affine |
| Вход | DICOM-серия (zip) | срезы MR; сортировка по ImagePositionPatient, RescaleSlope/Intercept, PixelSpacing |
| Выход | JSON | study_id, статус, форма и шаг объёма, tumor_volume_ml, tumor_voxels, срез с максимальной площадью, время обработки |
| Выход | NIfTI .nii.gz | бинарная маска опухоли с тем же шагом вокселя |
| Выход | PNG | срез МРТ с наложенной маской (красным) |

## 4. Архитектура (C4)

![C4 Level 1 — контекст](docs/img/c4_context.png)

*Рисунок 1 — C4 Level 1 — контекст*

![C4 Level 2 — контейнеры](docs/img/c4_container.png)

*Рисунок 2 — C4 Level 2 — контейнеры*

Компоненты (C4 Level 3): `io` (адаптеры форматов), `preprocess` (конвейер предобработки), `models` (стратегии сегментации), `storage` (S3, репозиторий исследований, очередь задач), `facade.TumorSegFacade` — единая точка входа для API и воркера, `viz` (визуализация).

## 5. Микросервисы и границы ответственности

*Таблица 2 — Микросервисы и границы ответственности*

| Сервис | Ответственность |
|---|---|
| tumorseg-api | Приём файла, проверка формата (сразу, до постановки в очередь), запись исходника в S3, создание исследования и задачи; выдача статуса, маски, превью |
| worker ×2 | Забирает задачи из очереди, сегментирует, считает объём, сохраняет маску и превью, обновляет исследование |
| PostgreSQL | Метаданные исследований (studies) и очередь задач (seg_jobs) |
| S3 (SeaweedFS) | Объекты raw/{id}.nii.gz, masks/{id}.nii.gz, previews/{id}.png |

## 6. Обмен между сервисами (вместо Kafka)

В стеке проекта (Python, PyTorch, MONAI, MinIO, FastAPI, PostgreSQL, Docker) брокера сообщений нет, и он здесь не нужен: поток — единицы исследований в минуту, а каждое сообщение тяжёлое (десятки мегабайт), поэтому файлы передаются через объектное хранилище, а между API и воркерами ходит только идентификатор задачи. Очередь реализована в PostgreSQL по схеме Producer–Consumer:

*Листинг 1 — Атомарное получение задачи воркером (tumorseg/storage.py)*

```
    def pop(self):
        with self._lock:
            return self.q.pop(0) if self.q else None


class PgRepo(StudyRepository, JobQueue):
    COLS = ["study_id", "patient_ref", "filename", "status", "shape", "spacing", "model", "tumor_volume_ml",
            "tumor_voxels", "max_slice", "error", "created_at", "processed_at", "processing_ms"]

    def __init__(self, dsn: str) -> None:
        from psycopg_pool import ConnectionPool

        self.pool = ConnectionPool(dsn, min_size=1, max_size=int(os.getenv("DB_POOL_SIZE", 5)), kwargs={"autocommit": True},
                                   open=True, timeout=30)

    def create(self, s):
        with self.pool.connection() as c:
            c.execute("INSERT INTO studies(study_id, patient_ref, filename, status, shape, spacing) VALUES (%s,%s,%s,%s,%s,%s) "
                      "ON CONFLICT (study_id) DO NOTHING",
                      (s["study_id"], s.get("patient_ref"), s["filename"], s["status"], json.dumps(s.get("shape")),
                       json.dumps(s.get("spacing"))))

    def update(self, study_id, **f):
        if not f:
            return
        for k in ("shape", "spacing"):
            if k in f:
                f[k] = json.dumps(f[k])
        sets = ", ".join(f"{k}=%s" for k in f)
        with self.pool.connection() as c:
            c.execute(f"UPDATE studies SET {sets} WHERE study_id=%s", (*f.values(), study_id))

    def _row(self, r):
        d = dict(zip(self.COLS, r))
        for k in ("created_at", "processed_at"):
            d[k] = d[k].isoformat() if d[k] else None
        return d

    def get(self, study_id):
        with self.pool.connection() as c:
            r = c.execute(f"SELECT {', '.join(self.COLS)} FROM studies WHERE study_id=%s", (study_id,)).fetchone()
        return self._row(r) if r else None

    def list(self, limit=50):
        with self.pool.connection() as c:
            rows = c.execute(f"SELECT {', '.join(self.COLS)} FROM studies ORDER BY created_at DESC LIMIT %s", (limit,)).fetchall()
        return [self._row(r) for r in rows]

    def push(self, study_id):
        with self.pool.connection() as c:
            c.execute("INSERT INTO seg_jobs(study_id) VALUES (%s) ON CONFLICT (study_id) DO UPDATE SET status='queued', "
                      "attempts=0, locked_at=NULL", (study_id,))

    def pop(self):
        """Атомарно забирает задачу: несколько воркеров не получат одну и ту же (SKIP LOCKED).
        Задачи «зависших» воркеров (locked_at старше 10 минут) возвращаются в очередь."""
        with self.pool.connection() as c, c.transaction():
            r = c.execute("""UPDATE seg_jobs SET status='running', attempts=attempts+1, locked_at=now()
                             WHERE study_id = (SELECT study_id FROM seg_jobs
                                               WHERE (status='queued' OR (status='running' AND locked_at < now() - interval '10 minutes'))
                                                 AND attempts < 3
                                               ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
                             RETURNING study_id""").fetchone()
        return r[0] if r else None
```

- `FOR UPDATE SKIP LOCKED` гарантирует, что два воркера не получат одну задачу (аналог consumer group: задачи распределяются между воркерами).
- Задача «зависшего» воркера (locked_at старше 10 минут) возвращается в очередь — аналог перебалансировки партиций; не более 3 попыток, затем статус failed (аналог DLQ) с текстом ошибки.
- PostgreSQL-очередь предусмотрена кодом и Docker Compose. В проверке 11.12.2026 выполнены локальный HTTP-инференс и тест очереди/воркера в памяти; работа нескольких процессов с PostgreSQL повторно не проверялась.
- При росте нагрузки (например, приём потока со всех томографов сети клиник) очередь заменяется на Kafka-топик `studies.queued` с ключом study_id без изменения фасада: интерфейс JobQueue (push/pop/done) уже отделён.

## 7. Схема БД и индексы

*Листинг 2 — sql/schema.sql (фрагмент)*

```
CREATE TABLE IF NOT EXISTS studies (
    study_id         TEXT PRIMARY KEY,
    patient_ref      TEXT,                       -- псевдонимизированный идентификатор пациента (без ФИО)
    filename         TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('queued', 'done', 'failed')),
    shape            JSONB,
    spacing          JSONB,                      -- шаг вокселя, мм
    model            TEXT,
    tumor_volume_ml  NUMERIC(10, 2),
    tumor_voxels     INTEGER,
    max_slice        INTEGER,
    error            TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at     TIMESTAMPTZ,
    processing_ms    INTEGER
);
CREATE INDEX IF NOT EXISTS studies_patient_idx ON studies (patient_ref, created_at DESC);
CREATE INDEX IF NOT EXISTS studies_status_idx ON studies (status) WHERE status <> 'done';

-- Очередь задач сегментации (Producer–Consumer, SELECT ... FOR UPDATE SKIP LOCKED)
```

Индексы: `studies_patient_idx (patient_ref, created_at DESC)` — история исследований пациента; частичный `studies_status_idx WHERE status <> 'done'` — мониторинг необработанных; частичный `seg_jobs_queue_idx WHERE status IN ('queued','running')` — быстрый выбор задачи из очереди при любом размере истории. Файлы не хранятся в БД: объёмы — в S3, в таблице только ключи и результаты.

## 8. API с примерами

*Таблица 3 — API с примерами*

| Метод | Путь | Описание |
|---|---|---|
| POST | /v1/studies | multipart: file (+ patient_ref); ?sync=true — сразу сегментировать |
| GET | /v1/studies | последние исследования |
| GET | /v1/studies/{id} | статус и объём |
| GET | /v1/studies/{id}/mask | маска .nii.gz |
| GET | /v1/studies/{id}/preview?slice=N | PNG-срез с маской |

Реальные запросы загрузки и получения результата, JSON-ответы, скриншоты Swagger и PNG, полученный от `/preview` 11.12.2026, приведены в [разделе 16](#16-проверенный-запуск-и-инференс).

## 9. Паттерны проектирования

*Таблица 4 — Паттерны проектирования*

| Паттерн | Где | Зачем |
|---|---|---|
| Pipeline | tumorseg/preprocess.py | предобработка — список стадий Volume → Volume (нормализация интенсивности, дополнение до кратного 16); стадии добавляются без изменения кода модели |
| Adapter | tumorseg/io.py | NiftiAdapter и DicomAdapter приводят разные форматы к единому Volume (массив + шаг вокселя) |
| Strategy | tumorseg/models.py | U-Net и пороговый baseline за интерфейсом segment(); выбор через SEG_MODEL |
| Repository | tumorseg/storage.py | StudyRepository и JobQueue (PostgreSQL / память), ObjectStorage (S3 / диск) |
| Facade | tumorseg/facade.py | submit / process / preview скрывают цепочку адаптер → конвейер → модель → хранилища от API и воркера |

*Листинг 3 — Facade: обработка исследования*

```
def process(self, sid: str, vol: Volume | None = None) -> dict:
    t0 = time.perf_counter()
    if vol is None:
        vol = read_volume("x.nii.gz", self.storage.get(f"raw/{sid}.nii.gz"))
    mask = self.model.segment(vol)
    voxels = int(mask.sum())
    self.storage.put(f"masks/{sid}.nii.gz", to_nifti_bytes(mask.astype(np.uint8), vol.spacing), "application/gzip")
    self.storage.put(f"previews/{sid}.png", overlay_png(vol.data, mask), "image/png")
    self.repo.update(sid, status="done", model=self.model.name, tumor_voxels=voxels,
                     tumor_volume_ml=round(voxels * vol.voxel_ml, 2),
                     max_slice=int(np.argmax(mask.sum((0, 1)))) if voxels else None,
                     processed_at=datetime.now(timezone.utc), processing_ms=int((time.perf_counter() - t0) * 1000))
    return self.repo.get(sid)
```

## 10. Docker и запуск

*Таблица 5 — Сервисы docker-compose*

| Сервис | Назначение |
|---|---|
| postgres | PostgreSQL 16, схема из sql/schema.sql |
| s3 | SeaweedFS с S3 API :9000 (официальные образы MinIO убраны из Docker Hub; код использует клиент minio-py по протоколу S3) |
| api | FastAPI :8000 |
| worker ×2 | сегментация (PyTorch CPU, MONAI) |
| tests (profile test) | pytest в контейнере |

Все прикладные сервисы собираются из одного Dockerfile (python:3.11-slim) и различаются командой запуска; конфигурация — через переменные окружения (секция `x-app`). `depends_on` ожидает успешную проверку PostgreSQL и запуск S3 перед прикладными сервисами. Kafka в этой конфигурации отсутствует. Команды ниже описывают предусмотренный запуск; полный Compose 11.12.2026 не запускался.

*Листинг 4 — Запуск*

```
docker compose up -d --build          # весь стек
docker compose ps                     # статусы и healthcheck
docker compose --profile test run --rm tests   # тесты в контейнере
python -m services.make_samples samples/        # примеры NIfTI и DICOM-серии
curl -F file=@samples/case_1.nii.gz -H 'X-API-Token: dev-token' localhost:8000/v1/studies
open http://localhost:8000/docs       # Swagger UI (токен: X-API-Token: dev-token)
docker compose down                   # остановить сервисы, сохранив тома данных
```

## 11. Тестирование и результаты

11.12.2026 выполнена команда `python -m pytest -q tests`: **13 passed, 18 warnings in 16.85s**. [Полный текст вывода](docs/evidence/tests.txt) сохранён без подмены результатов. Предупреждения относятся к устаревающим API зависимостей и режиму `torch.load`; ошибок тестов нет.

Проверены: синтетический случай; round-trip NIfTI для `.nii` и `.nii.gz` с сохранением шага; чтение DICOM-серии из zip; отказ на неподдерживаемом формате; нормализация и дополнение размера; 2.5D-вход; удаление мелких компонент; U-Net против baseline; сценарий «очередь → воркер → результат» в памяти; failed при отсутствии файла; API (загрузка, маска, превью, 401/404/422).

При проверке исправлена ошибка Windows: открытый `NamedTemporaryFile` не позволял `nibabel` повторно открыть NIfTI. Теперь адаптер пишет файл в `TemporaryDirectory`, закрывает его и только затем вызывает `nib.load`. Существующий тест расширен на оба формата NIfTI.

## 12–13. ML: данные, модель, метрики

**Статус результатов:** параметры обучения, таблица и графики этого раздела сохранены в проекте ранее; источник — [`models/metrics.json`](models/metrics.json). Обучение и полная оценка на 30 объёмах 11.12.2026 не повторялись. Новые измерения одного реального HTTP-инференса отделены в разделе 16.

**Датасет.** Генератор `tumorseg/synth.py` строит FLAIR-подобные объёмы 96×96×24 с шагом 1×1×3 мм: эллипсоид мозга с текстурой серого и белого вещества и желудочками, опухоль неправильной формы (ядро + отёк, иногда два очага), яркие артефакты-«ловушки», поле неоднородности (bias field), шум Райса и случайная шкала интенсивностей (разные сканеры). Обучение — 110 объёмов (10 без опухоли), валидация — 10, тест — 30 (5 без опухоли).

**Preprocessing**: z-score по вокселям мозга (снимает различия шкалы сканеров), дополнение до кратного 16. **Модель**: MONAI UNet 2D (каналы 16-32-64-128, residual-блоки, dropout 0.1, 205780 параметров) на 2.5D-входе — срез и два соседних как 3 канала; лосс DiceCE, Adam + cosine LR, 22 эпох, аугментация отражением, недосэмплирование пустых срезов. Постобработка: маска внутри мозга, удаление компонент меньше 60 вокселей.

*Таблица 6 — Сохранённое качество на синтетическом тесте (25 объёмов с опухолью, 5 без)*

| Метрика | U-Net (MONAI) | Порог (baseline) |
|---|---|---|
| Dice (среднее / медиана) | 0.876 / 0.890 | 0.431 / 0.383 |
| IoU | 0.783 | 0.288 |
| Ошибка объёма, мл (среднее / медиана) | 1.75 / 1.05 | 9.20 / 5.67 |
| Чувствительность (есть опухоль) | 100.0% | 92.0% |
| Специфичность (нет опухоли) | 100.0% | 100.0% |

![Кривая обучения: loss и Dice на валидации](docs/img/training_curve.png)

*Рисунок 3 — Кривая обучения: loss и Dice на валидации*

![Тестовые случаи: МРТ, разметка (зелёный), U-Net (красный)](docs/img/examples.png)

*Рисунок 4 — Тестовые случаи: МРТ, разметка (зелёный), U-Net (красный)*

**Ограничения.** Фантомы проще реальных МРТ (нет вариабельности анатомии, послеоперационных изменений, нескольких последовательностей T1/T1c/T2/FLAIR). Для дальнейших исследований нужны реальные данные с разметкой и отдельная оценка качества. Для подключения другой архитектуры необходимо реализовать интерфейс `SegmentationStrategy` и добавить её в фабрику `make_strategy`; текущая фабрика поддерживает только U-Net и пороговый baseline.

## 14. RL

Не применяется: задача — сегментация с учителем.

## 15. Выводы и распределение работы

- Реализованы API, адаптеры NIfTI/DICOM, U-Net, файловое/S3-хранилище и очередь задач в памяти/PostgreSQL. Новый локальный HTTP-запуск подтверждён в разделе 16; распределённый стенд в этой проверке не запускался.
- В сохранённой оценке синтетического теста U-Net имеет Dice 0.876 против 0.431 у порогового метода и медианную ошибку объёма 1.05 мл; это не метрики реальных пациентов.
- Применены паттерны Pipeline, Adapter, Strategy, Repository, Facade.
- Развитие: многоканальный вход (несколько МР-последовательностей), 3D-модель, раздельная сегментация ядра, отёка и некроза, интеграция с PACS по DICOMweb.

*Таблица 7 — Распределение работы (проект выполнен индивидуально)*

| Работа | Исполнитель |
|---|---|
| Постановка задачи, требования, архитектура (C4) | Леонов Дмитрий |
| Микросервисы, очередь PostgreSQL, хранилища | Леонов Дмитрий |
| Данные, модели, обучение и оценка | Леонов Дмитрий |
| API, Docker, тесты, отчёт | Леонов Дмитрий |

## 16. Проверенный запуск и инференс

**Дата: 11.12.2026.** Выполнен настоящий HTTP-запуск `uvicorn services.api:app` на `http://127.0.0.1:18202`. Сервис загрузил сохранённый файл `models/unet_tumor.pt`, использовал CPU и стратегию `unet`. Метаданные исследований находились в `InMemoryRepo`, исходники и маски — в отдельном временном файловом хранилище. Процесс Uvicorn остановлен после сохранения доказательств.

### Вход и последовательность запроса

Вход — [синтетический NIfTI-файл](docs/evidence/input_seed_7001.nii.gz), созданный `tumorseg.synth.make_case(seed=7001, tumor=True)`: `96 × 96 × 24`, тип `float32`, шаг вокселя `1 × 1 × 3 мм`. Соответствующая [эталонная маска](docs/evidence/ground_truth_seed_7001.nii.gz) сохранена отдельно. Seed 7001 не входит в диапазоны генератора обучения 1000–1109, валидации 5000–5009 и сохранённой тестовой оценки 9000–9024/9500–9504; это отдельный демонстрационный случай из того же синтетического генератора.

| Шаг | Реальный запрос | HTTP | Сохранённый результат |
|---|---|---|---|
| Проверка сервиса | `GET /health` | 200 | [`health.json`](docs/evidence/health.json): `status=ok`, `model=unet` |
| Загрузка и инференс | `POST /v1/studies?sync=true`, multipart `file` + `patient_ref` | 202 | [`upload_response.json`](docs/evidence/upload_response.json): `status=done` |
| Получение результата | `GET /v1/studies/6a244604432e` | 200 | [`study_response.json`](docs/evidence/study_response.json) |
| Получение маски | `GET /v1/studies/6a244604432e/mask` | 200 | [`predicted_mask.nii.gz`](docs/evidence/predicted_mask.nii.gz) |
| Получение визуализации | `GET /v1/studies/6a244604432e/preview` | 200 | [`api_preview.png`](docs/evidence/api_preview.png) |

Для защищённых методов использован демонстрационный заголовок `X-API-Token: dev-token`. Полные параметры запросов, статусы и хеши ответов находятся в [`http_trace.json`](docs/evidence/http_trace.json); фактические обращения к Uvicorn — в [`server.log`](docs/evidence/server.log).

### Фактический результат модели

Идентификатор исследования — `6a244604432e`, идентификатор демонстрационных данных — `SYNTHETIC-DEMO-7001`, модель — `unet`, статус — `done`. Модель выделила **6998 вокселей**. API вернул округлённый объём **20.99 мл**, индекс среза с максимальной площадью **13** и `processing_ms=161`. Последнее значение измеряет обработку внутри фасада для одного запроса и не является нагрузочным бенчмарком.

Метрики ниже вычислены по маске, скачанной через HTTP, и сохранённой эталонной маске того же входа. Это измерения **одного синтетического объёма**, а не качество на реальных пациентах или на полном тестовом наборе.

| Метрика | Значение |
|---|---|
| Dice | 0.9426799193 |
| IoU | 0.8915747809 |
| Число вокселей в эталонной маске | 6383 |
| Число вокселей в предсказанной маске | 6998 |
| Объём по эталонной маске | 19.149 мл |
| Объём по предсказанной маске до округления API | 20.994 мл |
| Абсолютная ошибка объёма | 1.845 мл |

![Реальный ответ сервиса в Swagger UI, HTTP 200](docs/img/service_swagger_response_body.png)

*Рисунок 5 — Ответ `GET /v1/studies/6a244604432e`, полученный нажатием Execute в реальном Swagger UI 11.12.2026. Это снимок области ответа браузера. [Полный снимок метода с параметрами и URL](docs/img/service_swagger_result.png) и [снимок проверки /health](docs/img/service_swagger_health.png) также приложены.*

![PNG, фактически возвращённый API: синтетический срез с маской U-Net](docs/img/service_mask_preview.png)

*Рисунок 6 — Тело ответа `/preview`, сохранённое без перерисовки: красным показана предсказанная маска на синтетическом срезе 13. Сам NIfTI-объём маски доступен по ссылке в таблице шагов.*

### Воспроизведение и происхождение файлов

Из папки проекта в Python-окружении с установленными зависимостями:

```bash
python -m pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
python -m pytest -q tests
python scripts/capture_evidence.py
```

[`capture_evidence.py`](scripts/capture_evidence.py) сам запускает Uvicorn, генерирует тот же вход, выполняет запросы, сохраняет маску/превью и пересчитывает Dice/IoU. При повторном запуске `study_id`, время запроса и длительность будут другими; содержимое детерминированного входа задаётся seed 7001. Доказательства в `docs/evidence/` будут обновлены.

Для повторения именно браузерных скриншотов в Windows с установленными Node.js и Edge можно выполнить:

```powershell
npm install --prefix "$env:TEMP/tumorseg-browser" playwright
python scripts/capture_evidence.py --node node --browser "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" --playwright-module "$env:TEMP/tumorseg-browser/node_modules/playwright"
```

Скрипт [`capture_swagger.cjs`](scripts/capture_swagger.cjs) открывает `/docs`, нажимает Try it out/Execute для настоящих методов и снимает отображённые ответы. Он не подменяет сетевые ответы и не создаёт макет интерфейса. Для загрузки штатных ресурсов Swagger UI требуется доступ к CDN.

Среда этой проверки: Windows, Python **3.12.14**, PyTorch **2.5.1+cpu**, MONAI **1.4.0**, nibabel **5.3.2**, NumPy **1.26.4**, FastAPI **0.115.5**, Uvicorn **0.32.1**. Версия Edge **158.0.4370.61** и время снимков находятся в [`browser_capture.json`](docs/evidence/browser_capture.json). Полный перечень версий, входные параметры, результаты и SHA-256 — в [`manifest.json`](docs/evidence/manifest.json).

SHA-256 сохранённой модели: `1987014ab05464512984ee9abdeb79a9b00d058e0aa69358e0223aee75799e6c`.

SHA-256 входного NIfTI: `a602283feecaf13feabdc34fc0473a9c44d96057b46e650d5db16252a59b4c4b`.

SHA-256 полученной маски: `b42c3c2f14a1db9c61bd30127ce87b6a27d1a8f2354fdcb5ceb643163090b022`.

### Границы проверки

Подтверждены загрузка NIfTI по HTTP, реальный инференс сохранённой U-Net, выдача результата, скачивание маски и визуализации, а также 13 автоматических тестов. DICOM проверен автоматическим тестом адаптера; браузерная демонстрация использует NIfTI. Docker Compose, PostgreSQL, S3 и отдельные процессы воркеров в этом запуске не проверялись. Обучение и полная историческая оценка не повторялись. Реальных медицинских данных и клинической валидации в этой проверке нет.
