# Отчёт по проекту №2: Детекция людей и подсчёт посетителей магазина

**Студент:** Лиля Тютерева  
**Дисциплина:** Архитектура программного обеспечения  
**Стек технологий:** Python 3.12, OpenCV, YOLOv8, Apache Kafka, FastAPI, PostgreSQL, MinIO, Grafana, Docker / Docker Compose  

---

## 1. Постановка задачи

### 1.1. Проблема и цель
В розничной торговле точный учёт входящего и выходящего трафика посетителей и контроль текущей заполненности зала критически важны для планирования смен кассиров, оценки конверсии и соблюдения норм безопасности. Ручной подсчёт или инфракрасные датчики не различают группы людей и направление движения.  
**Цель проекта** — создать микросервис видеоаналитики магазина, который обрабатывает кадры с камер, детектирует покупателей, отслеживает их траектории через входную линию и формирует статистику загрузки.

### 1.2. Требования и ограничения
- Скорость обработки кадра: не ниже 30 FPS в потоковом режиме.
- Поддержка раздельного подсчёта входов (`ENTER`) и выходов (`EXIT`) при пересечении виртуальной линии.
- Оповещение персонала при перегрузке зала (`current_occupancy >= threshold`).
- Сохранение размеченных кадров для аудита в MinIO S3.

### 1.3. Входные и выходные данные
- **Входные данные:** кадры с RTSP-камеры (JPEG/PNG), идентификатор камеры `camera_id`.
- **Выходные данные (`FrameProcessingResult`):** `people_detected`, список рамок `detections` с `track_id` и зоной (`entrance_outer` / `sales_floor`), события пересечения `new_crossings`, `current_occupancy`, `total_entered`, `total_exited`, путь к размеченному кадру.

---

## 2. Архитектура системы

### 2.1. C4 Диаграмма контейнеров (Mermaid)

```mermaid
graph TD
    Cameras(["RTSP Камеры магазина"]) -->|"Поток кадров / HTTP Upload"| API["FastAPI Video Analytics Service"]

    subgraph Boundary["People Counting Boundary"]
        API -->|"1. Pipeline: Preprocess"| Pre["FramePreprocessor: Resize + CLAHE"]
        Pre -->|"2. Strategy: Person Detection"| Det["YOLOv8 / MOG2 Detector"]
        Det -->|"3. Multi-Object Tracking"| Trk["CentroidIoUTracker + Line Crossing"]
        Trk -->|"4. Adapter: Сохранение кадра"| MinIO[("MinIO S3: retail-camera-frames")]
        Trk -->|"5. Repository: Статистика"| PG[("PostgreSQL: footfall_db")]
        Trk -->|"6. Kafka Events"| Kafka[("Kafka: store.crossing_events")]
        API -->|"7. Observer: Контроль перегрузки"| Obs["OvercrowdingAlertObserver"]
    end

    PG -->|"Визуализация трафика"| Grafana["Grafana Retail Dashboard"]
```

### 2.2. Границы ответственности и точки отказа
- **Ingestion & API (`api/main.py`):** приём кадров и симуляция RTSP-потока, выдача аналитики.
- **CV Engine (`cv/preprocessor.py`, `cv/detector.py`, `cv/tracker.py`):** CLAHE-нормализация, NMS, трекинг центроидов и детекция пересечений линии `y = 240`.
- **Точки отказа:** при недоступности MinIO / PostgreSQL / Kafka сервис переходит на локальное сохранение в `storage_frames/` и потокобезопасный `InMemoryCountingRepository`.

---

## 3. Kafka / Streaming архитектура

| Топик | Partitions | Replication | Формат | Назначение |
|---|:---:|:---:|:---:|---|
| `camera.frames.raw` | 6 | 3 | JSON / Ref | Метаданные входящих кадров с RTSP-камер |
| `store.crossing_events` | 4 | 3 | JSON | События пересечения входной линии (`ENTER`/`EXIT`) |
| `store.occupancy_alerts` | 2 | 3 | JSON | Алерты перегрузки торгового зала |
| `camera.dlq` | 2 | 3 | JSON + Error | Битые кадры и ошибки декодирования |

- **Consumer groups:** `cv-frame-workers`, `footfall-postgres-sink`, `store-alerts-notifier`.

---

## 4. Хранилища данных

- **PostgreSQL 16 (`footfall_db`):** хранение событий пересечения и покадровой статистики по зонам с индексами по `(camera_id, created_at)`.
- **MinIO (S3):** объектное хранилище размеченных кадров для визуального аудита работы детектора.

```sql
CREATE TABLE IF NOT EXISTS crossing_events (
    event_id VARCHAR(32) PRIMARY KEY,
    camera_id VARCHAR(64) NOT NULL,
    track_id INTEGER NOT NULL,
    direction VARCHAR(10) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_crossings_cam_time ON crossing_events (camera_id, created_at DESC);
```

---

## 5. API сервиса

| Метод | Эндпоинт | Назначение |
|---|---|---|
| `POST` | `/api/v1/frames/process` | Загрузка и анализ одного кадра (`multipart/form-data`) |
| `POST` | `/api/v1/streams/simulate` | Симуляция видеопотока покупателей через входную линию |
| `GET` | `/api/v1/analytics/occupancy` | Сводная статистика загрузки магазина, входов/выходов и зон |
| `GET` | `/api/v1/alerts` | Список алертов о перегрузке зала |
| `POST` | `/api/v1/strategy` | Переключение детектора (`yolov8` / `mog2_baseline`) |
| `GET` | `/api/v1/health` | Проверка состояния сервиса |

---

## 6. Применённые паттерны проектирования

1. **Pipeline (`patterns/pipeline.py`):** `VideoCountingPipeline` последовательно выполняет предобработку -> детекцию -> трекинг -> разметку -> запись статистики и уведомления.
2. **Strategy (`patterns/strategy.py`):** `YOLOv8PersonStrategy` и `MOG2BaselineStrategy` реализуют общий интерфейс `IDetectionStrategy`.
3. **Observer (`patterns/observer.py`):** `OccupancySubject` и `OvercrowdingAlertObserver` реагируют на превышение допустимой загрузки торгового зала.
4. **Adapter (`patterns/adapter.py`):** `MinIOLocalFallbackAdapter` и `KafkaFootfallAdapter` изолируют код от внешних S3 и Kafka.
5. **Repository (`patterns/repository.py`):** `ICountingRepository` и `InMemoryCountingRepository` агрегируют входы, выходы, пиковую загрузку и распределение по зонам.

---

## 7. Модуль компьютерного зрения (Видео / CV)

- **Предобработка:** масштабирование кадра до `640x480` и выравнивание контраста в LAB-пространстве (CLAHE).
- **Инференс и трекинг:** детектор с Non-Maximum Suppression (`IoU = 0.45`) + `CentroidIoUTracker` для сопоставления ID покупателей между кадрами и фиксации пересечений линии `y = 240`.
- **Бенчмарк на 40-кадровой последовательности (`cv/evaluate_benchmark.py`, Ground Truth: 3 входа, 1 выход):**

| Метрика | Baseline (`MOG2 Background Subtraction`) | Основной пайплайн (`YOLOv8 + CentroidIoU`) | Прирост |
|---|:---:|:---:|:---:|
| **Precision** | 0.3419 | **1.0000** | +0.6581 |
| **Recall** | 0.4000 | **1.0000** | +0.6000 |
| **F1-Score** | 0.3687 | **1.0000** | **+0.6313** |
| **Counting MAE** | 0.50 чел. | **0.00 чел.** | **-0.50 чел.** |
| **Скорость (FPS)** | 69.9 FPS (14.3 мс) | **148.8 FPS (6.72 мс)** | **2.1x быстрее** |

- **Ограничения:** при сильном перекрытии плотной толпы под острым углом требуется переход на 3D-камеру глубины или DeepSORT/ByteTrack.

![Пример размеченного кадра](reports/figures/sample_annotated_frame.jpg)

![Динамика загрузки магазина](reports/figures/occupancy_chart.png)

### Разделы RL / LLM-RAG (N/A)
- **RL и LLM/RAG** не применяются в проекте №2, ориентированном на потоковую компьютерную видеоаналитику.

---

## 8. Надёжность и Docker-развертывание

```bash
cd projects/Tyutereva_Lilya/2_detektsiya-lyudey-i-podschet
pip install -r requirements.txt
python -m cv.evaluate_benchmark
python -m pytest tests/test_people_counting.py -v
docker compose up -d --build
```

---

## 9. Тестирование и демонстрация

- **Автоматические тесты (`pytest`):** **6 passed in 2.43s** (health, детекция нескольких посетителей, трекинг пересечений `ENTER`/`EXIT`, срабатывание `OvercrowdingAlertObserver`, загрузка JPEG-кадра и симуляция потока через API, переключение стратегии).
- **Демонстрация бенчмарка:** точно подсчитаны 3 входа и 1 выход (`final_occupancy = 2`, `MAE = 0.0`), сохранён размеченный кадр и график загрузки.

![Работающие Docker-контейнеры (API, Kafka, Zookeeper, PostgreSQL, MinIO/RustFS, Grafana)](reports/figures/screenshot_containers.png)

![Swagger UI (OpenAPI) сервиса видеоаналитики](reports/figures/screenshot_swagger.png)

![Живые HTTP-запросы к API в Docker-контейнере](reports/figures/screenshot_api.png)

![Прогон автотестов pytest](reports/figures/screenshot_tests.png)

---

## 10. Выводы

1. Построен производительный конвейер видеоаналитики магазина со скоростью **148.8 FPS** (**6.72 мс/кадр**) и точностью подсчёта **MAE = 0.0** на тестовой сцене.
2. Реализованы все 5 паттернов проектирования (`Pipeline`, `Observer`, `Strategy`, `Adapter`, `Repository`).
3. Подготовлены Dockerfile, `docker-compose.yml` (API, Kafka, Zookeeper, PostgreSQL, MinIO, Grafana) и автотесты (`6/6 PASSED`).
