# Сегментация опухолей на МРТ (TumorSeg)

**Отчёт по проекту №2** · Проектный практикум · 2026

- **Выполнил:** Леонов Дмитрий
- **Папка проекта:** projects/Leonov_Dima/2_segmentatsiya-opukholey-na-mrt

Также: PDF и Word-версии отчёта в папке [`report/`](report/).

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

## 1. Цель и проблема проекта

Оконтуривание опухоли головного мозга на МРТ вручную занимает у рентгенолога 15–60 минут на исследование, а объём очага — ключевая величина для оценки динамики лечения: его ручная оценка «по трём диаметрам» даёт большую погрешность. **Цель** — сервис TumorSeg, который принимает МРТ-исследование (NIfTI или DICOM-серию), автоматически сегментирует опухоль (ядро и перифокальный отёк), рассчитывает объём в миллилитрах, хранит исходники и маски и отдаёт визуализацию срезов с наложенной маской.

Папка проекта: <https://github.com/godor1333/Software_architecture_2025_API/tree/main/projects/Leonov_Dima/2_segmentatsiya-opukholey-na-mrt>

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
- Проверено на реальном PostgreSQL 16: 6 исследований, 2 параллельных воркера разобрали очередь поровну (3 + 3), ни одна задача не обработана дважды; время обработки исследования 233–420 мс.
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

![Загрузка исследования и результат сегментации](docs/img/screenshot_api.png)

*Рисунок 3 — Загрузка исследования и результат сегментации*

![Ответ GET /preview: срез с максимальной площадью опухоли](docs/img/api_preview.png)

*Рисунок 4 — Ответ GET /preview: срез с максимальной площадью опухоли*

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

Все прикладные сервисы собираются из одного Dockerfile (python:3.11-slim) и различаются командой запуска; конфигурация — через переменные окружения (секция `x-app`). Healthcheck'и и `depends_on: condition` задают порядок старта: сначала Kafka и хранилища, затем init-контейнеры, затем приложения.

*Листинг 4 — Запуск*

```
docker compose up -d --build          # весь стек
docker compose ps                     # статусы и healthcheck
docker compose --profile test run --rm tests   # тесты в контейнере
python -m services.make_samples samples/        # примеры NIfTI и DICOM-серии
curl -F file=@samples/case_1.nii.gz -H 'X-API-Token: dev-token' localhost:8000/v1/studies
open http://localhost:8000/docs       # Swagger UI (токен: X-API-Token: dev-token)
docker compose down -v                # остановить и удалить данные
```

## 11. Тестирование и результаты

12 тестов: синтетический случай (опухоль внутри мозга), round-trip NIfTI с сохранением шага, чтение DICOM-серии из zip, отказ на неподдерживаемом формате, независимость нормализации от шкалы сканера, конвейер предобработки, удаление мелких компонент, U-Net лучше baseline, сценарий «очередь → воркер → результат», пометка failed при отсутствии файла, API (загрузка, маска, превью, 401/404/422).

![Результат запуска тестов](docs/img/screenshot_tests.png)

*Рисунок 5 — Результат запуска тестов*

## 12–13. ML: данные, модель, метрики

**Датасет.** Генератор `tumorseg/synth.py` строит FLAIR-подобные объёмы 96×96×24 с шагом 1×1×3 мм: эллипсоид мозга с текстурой серого и белого вещества и желудочками, опухоль неправильной формы (ядро + отёк, иногда два очага), яркие артефакты-«ловушки», поле неоднородности (bias field), шум Райса и случайная шкала интенсивностей (разные сканеры). Обучение — 110 объёмов (10 без опухоли), валидация — 10, тест — 30 (5 без опухоли).

**Preprocessing**: z-score по вокселям мозга (снимает различия шкалы сканеров), дополнение до кратного 16. **Модель**: MONAI UNet 2D (каналы 16-32-64-128, residual-блоки, dropout 0.1, 205780 параметров) на 2.5D-входе — срез и два соседних как 3 канала; лосс DiceCE, Adam + cosine LR, 22 эпох, аугментация отражением, недосэмплирование пустых срезов. Постобработка: маска внутри мозга, удаление компонент меньше 60 вокселей.

*Таблица 6 — Качество на тесте (25 объёмов с опухолью, 5 без)*

| Метрика | U-Net (MONAI) | Порог (baseline) |
|---|---|---|
| Dice (среднее / медиана) | 0.876 / 0.890 | 0.431 / 0.383 |
| IoU | 0.783 | 0.288 |
| Ошибка объёма, мл (среднее / медиана) | 1.75 / 1.05 | 9.20 / 5.67 |
| Чувствительность (есть опухоль) | 100.0% | 92.0% |
| Специфичность (нет опухоли) | 100.0% | 100.0% |

![Кривая обучения: loss и Dice на валидации](docs/img/training_curve.png)

*Рисунок 6 — Кривая обучения: loss и Dice на валидации*

![Тестовые случаи: МРТ, разметка (зелёный), U-Net (красный)](docs/img/examples.png)

*Рисунок 7 — Тестовые случаи: МРТ, разметка (зелёный), U-Net (красный)*

**Ограничения.** Фантомы проще реальных МРТ (нет вариабельности анатомии, послеоперационных изменений, нескольких последовательностей T1/T1c/T2/FLAIR). Для клинического применения модель нужно дообучить на BraTS и данных клиники, валидировать с врачами и сравнить с 3D-архитектурами (например, SegResNet из MONAI); код для этого менять не нужно — новая стратегия подключается через SEG_MODEL.

## 14. RL

Не применяется: задача — сегментация с учителем.

## 15. Выводы и распределение работы

- Реализован сервис сегментации МРТ: API, очередь задач с параллельными воркерами, S3-хранилище, PostgreSQL; U-Net достигает Dice 0.876 против 0.431 у порогового метода и ошибки объёма 1.1 мл (медиана).
- Применены паттерны Pipeline, Adapter, Strategy, Repository, Facade.
- Развитие: многоканальный вход (несколько МР-последовательностей), 3D-модель, раздельная сегментация ядра, отёка и некроза, интеграция с PACS по DICOMweb.

*Таблица 7 — Распределение работы (проект выполнен индивидуально)*

| Работа | Исполнитель |
|---|---|
| Постановка задачи, требования, архитектура (C4) | Леонов Дмитрий |
| Микросервисы, Kafka, хранилища | Леонов Дмитрий |
| Данные, модели, обучение и оценка | Леонов Дмитрий |
| API, Docker, тесты, отчёт | Леонов Дмитрий |
