# Отчёт по проекту №2: Детекция людей и подсчёт посетителей магазина

**Студент:** Лиля Тютерева  
**Дисциплина:** Архитектура программного обеспечения  
**Стек технологий:** Python 3.12, OpenCV, YOLOv8n (ONNX Runtime), Apache Kafka, FastAPI, PostgreSQL, MinIO (RustFS S3), Grafana, Docker / Docker Compose  

---

## 1. Постановка задачи

### 1.1. Проблема и цель
В розничной торговле точный учёт входящего и выходящего трафика посетителей и контроль текущей заполненности зала критически важны для планирования смен, оценки конверсии и соблюдения норм безопасности. Классическое вычитание фона (MOG2) теряет остановившихся возле полок покупателей и дробит силуэты при перекрытиях.  
**Цель проекта** — создать микросервис видеоаналитики магазина на базе нейросетевого детектора **YOLOv8n** и многообъектного трекера (`IoU + Centroid Tracker`), обрабатывающий реальный видеопоток (`data/retail_entrance.mp4`), фиксирующий пересечения линии входа/выхода и формирующий статистику загрузки по проходам.

### 1.2. Требования и ограничения
- Детекция реальных людей классом `person` (COCO class 0) с фильтрацией ложных срабатываний (`confidence >= 0.42`, NMS `IoU = 0.45`).
- Поддержка раздельного подсчёта входов (`ENTER`) и выходов (`EXIT`) при пересечении линии подсчёта (`y = 215`) с гистерезисом `min_hits >= 2`.
- Оповещение персонала при превышении порога одновременного числа покупателей в зоне.
- Сохранение размеченных кадров в S3-совместимое хранилище MinIO.

### 1.3. Входные и выходные данные
- **Входные данные:** кадры с камеры магазина (`JPEG/PNG`) или видеофайл `data/retail_entrance.mp4` (`720x404`, `59.94 fps`).
- **Выходные данные (`FrameProcessingResult`):** `people_detected`, рамки `detections` с `track_id`, уверенностью и зоной (`left_aisle` / `right_aisle`, `near_zone` / `far_zone`), события `new_crossings`, `current_occupancy`, `total_entered`, `total_exited`, ссылка на размеченный кадр в S3.

---

## 2. Архитектура системы

### 2.1. C4 Диаграмма контейнеров (Mermaid)

```mermaid
graph TD
    Cameras(["Камера магазина / retail_entrance.mp4"]) -->|"Поток кадров / HTTP Upload"| API["FastAPI Video Analytics Service"]

    subgraph Boundary["People Counting Boundary"]
        API -->|"1. Pipeline: Preprocess"| Pre["FramePreprocessor: Resize + CLAHE"]
        Pre -->|"2. Strategy: Person Detection"| Det["YOLOv8n ONNX / MOG2 Baseline"]
        Det -->|"3. Multi-Object Tracking"| Trk["IoUCentroidTracker + Line Crossing"]
        Trk -->|"4. Adapter: Сохранение кадра"| MinIO[("MinIO S3: retail-camera-frames")]
        Trk -->|"5. Repository: Статистика"| PG[("PostgreSQL: footfall_db")]
        Trk -->|"6. Kafka Events"| Kafka[("Kafka: store.crossing_events")]
        API -->|"7. Observer: Контроль перегрузки"| Obs["OvercrowdingAlertObserver"]
    end

    PG -->|"Визуализация трафика"| Grafana["Grafana Retail Dashboard"]
```

### 2.2. Блок-схема алгоритма покадровой обработки видео (`cv/video_counter.py`)

![Блок-схема алгоритма детекции и подсчёта посетителей](reports/figures/cv_pipeline_flowchart.png)

### 2.2. Границы ответственности и точки отказа
- **Ingestion & API (`api/main.py`):** приём отдельных кадров (`/api/v1/frames/process`) и пакетная обработка видеопотока (`/api/v1/videos/process`).
- **CV Engine (`cv/preprocessor.py`, `cv/detector.py`, `cv/tracker.py`):** CLAHE-нормализация, инференс `models_weights/yolov8n.onnx` через `onnxruntime`, NMS и трекинг с траекториями.
- **Точки отказа:** при недоступности S3 / PostgreSQL / Kafka сервис сохраняет кадры в локальный буфер `storage_frames/` и агрегирует статистику в потокобезопасном `InMemoryCountingRepository`.

---

## 3. Kafka / Streaming архитектура

| Топик | Partitions | Replication | Формат | Назначение |
|---|:---:|:---:|:---:|---|
| `camera.frames.raw` | 6 | 3 | JSON / Ref | Метаданные входящих кадров с камер |
| `store.crossing_events` | 4 | 3 | JSON | События пересечения линии (`ENTER`/`EXIT`) |
| `store.occupancy_alerts` | 2 | 3 | JSON | Алерты перегрузки торгового зала |
| `camera.dlq` | 2 | 3 | JSON + Error | Битые кадры и ошибки декодирования |

- **Consumer groups:** `cv-frame-workers`, `footfall-postgres-sink`, `store-alerts-notifier`.

---

## 4. Хранилища данных

- **PostgreSQL 16 (`footfall_db`):** хранение событий пересечения и покадровой статистики по проходам магазина с индексом по `(camera_id, created_at)`.
- **MinIO / S3 (`retail-camera-frames`):** объектное хранилище размеченных кадров с рамками и траекториями.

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

### 5.1. Эндпоинты

| Метод | Эндпоинт | Назначение |
|---|---|---|
| `POST` | `/api/v1/frames/process` | Загрузка и анализ реального кадра (`multipart/form-data`) |
| `POST` | `/api/v1/videos/process` | Обработка видеопотока `data/retail_entrance.mp4` через YOLOv8n + трекер |
| `GET` | `/api/v1/analytics/occupancy` | Сводная статистика загрузки магазина, входов/выходов и проходов |
| `GET` | `/api/v1/alerts` | Список алертов о высокой загрузке зала |
| `POST` | `/api/v1/strategy` | Переключение детектора (`yolov8n_onnx` / `mog2_baseline`) |
| `GET` | `/api/v1/health` | Проверка состояния сервиса и загрузки весов YOLOv8n |

### 5.2. Пример запроса и ответа

**Запрос (`POST /api/v1/videos/process?camera_id=cam_retail_main&start_frame=1200&max_frames=10&stride=30`):**
```json
[
  {
    "frame_id": "a91c4e02",
    "camera_id": "cam_retail_main",
    "frame_index": 1470,
    "people_detected": 3,
    "current_occupancy": 2,
    "total_entered": 2,
    "total_exited": 0,
    "annotated_frame_path": "s3://retail-camera-frames/cam_retail_main_frame_1350.jpg",
    "processing_time_ms": 96.4
  }
]
```

---

## 6. Применённые паттерны проектирования

1. **Pipeline (`patterns/pipeline.py`):** `VideoCountingPipeline` последовательно выполняет предобработку -> детекцию YOLOv8n -> трекинг -> разметку -> запись статистики и уведомления.
2. **Strategy (`patterns/strategy.py`):** `YOLOv8OnnxStrategy` и `MOG2BaselineStrategy` реализуют общий интерфейс `IDetectionStrategy`.
3. **Observer (`patterns/observer.py`):** `OccupancySubject` и `OvercrowdingAlertObserver` реагируют на превышение допустимой загрузки торгового зала.
4. **Adapter (`patterns/adapter.py`):** `MinIOLocalFallbackAdapter` и `KafkaFootfallAdapter` изолируют код от внешних S3 и Kafka.
5. **Repository (`patterns/repository.py`):** `ICountingRepository` и `InMemoryCountingRepository` агрегируют входы, выходы, пиковую загрузку и распределение по зонам.

---

## 7. Модуль компьютерного зрения (Видео / CV)

- **Предобработка:** приведение кадра к `720x404` и CLAHE-выравнивание яркости в LAB-пространстве (`cv/preprocessor.py`).
- **Модель детекции:** предобученная **YOLOv8n** (`models_weights/yolov8n.onnx`, COCO class 0 `person`, letterbox `640x640`, OpenCV `cv2.dnn.NMSBoxes`).
- **Трекер:** `IoUCentroidTracker` сопоставляет объекты между кадрами по взвешенной матрице `(1 - IoU)` + расстояние центроидов, хранит историю траекторий (до 25 точек) и фиксирует пересечения линии по нижней опорной точке (`0.72 * height`).
- **Результаты на реальном видео `data/retail_entrance.mp4` (221 кадр с шагом `stride = 15`, `cv/evaluate_benchmark.py`):**

| Метрика | Baseline (`MOG2 Background Subtraction`) | Основная модель (`YOLOv8n ONNX + IoU Tracker`) |
|---|:---:|:---:|
| **Среднее объектов на кадре** | 1.64 (теряет стоящих у полок людей) | **3.71** (устойчивая детекция в проходах) |
| **Максимум в кадре** | 7 (дробление теней и отражений) | **5** (точное число покупателей) |
| **Средняя уверенность (Confidence)** | — | **0.7999 (80.0%)** |
| **Уникальных треков / Входов / Выходов** | 9 входов / 7 выходов (шум контуров) | **7 треков / 5 входов / 2 выхода** |
| **Задержка / Скорость на CPU** | 6.27 мс (159.6 FPS) | **95.01 мс (10.5 FPS)** |

- **Ограничения:** на CPU без GPU пропускная способность YOLOv8n составляет ~10 FPS, поэтому в продакшене для RTSP-камер 30–60 FPS применяется прореживание кадров (`stride`) или ускорение на TensorRT/GPU.

![Размеченный кадр 1 с детекциями YOLOv8n и траекторией](reports/figures/sample_annotated_frame.jpg)

![Размеченный кадр 2 с несколькими покупателями](reports/figures/sample_annotated_frame_2.jpg)

![Сравнение YOLOv8n и MOG2 по реальному видео магазина](reports/figures/occupancy_chart.png)

### Разделы RL / LLM-RAG (N/A)
- **RL и LLM/RAG** не применяются в проекте №2, ориентированном на потоковую компьютерную видеоаналитику.

---

## 8. Надёжность и Docker-развертывание

```bash
cd projects/Tyutereva_Lilya/2_detektsiya-lyudey-i-podschet
pip install -r requirements.txt
python -m cv.evaluate_benchmark
docker compose up -d --build
docker compose exec -T people-counting-api python -m pytest -v
```

---

## 9. Тестирование и демонстрация

- **Автоматические тесты (`pytest` внутри контейнера):** **7 passed** (health с проверкой загруженных весов `yolov8n.onnx`, детекция реальных покупателей на кадре видео, трекинг последовательности реального видеопотока, срабатывание `OvercrowdingAlertObserver`, загрузка реального кадра и эндпоинт `/api/v1/videos/process`, переключение стратегии, автономный видеопайплайн `VideoWriter`).

![Работающие Docker-контейнеры (API, Kafka, Zookeeper, PostgreSQL, MinIO/RustFS, Grafana)](reports/figures/screenshot_containers.png)

![Swagger UI (OpenAPI) сервиса видеоаналитики](reports/figures/screenshot_swagger.png)

![Запросы обработки видеопотока и аналитики в Docker-контейнере (часть 1)](reports/figures/screenshot_api_1.png)

![Запросы переключения стратегии и алертов перегрузки зала (часть 2)](reports/figures/screenshot_api_2.png)

![Прогон автотестов pytest внутри контейнера](reports/figures/screenshot_tests.png)

---

## 10. Выводы

1. Реализован реальный CV-конвейер подсчёта посетителей магазина на базе предобученной **YOLOv8n** (`onnxruntime`) и IoU-трекера с траекториями, проверенный на реальном видео `data/retail_entrance.mp4` (221 кадр, средняя уверенность **80.0%**, 7 уникальных треков).
2. Показано преимущество YOLOv8n перед классическим `MOG2`: нейросеть стабильно удерживает остановившихся у витрин покупателей (`3.71` чел/кадр против `1.64` у MOG2) и не дробит силуэты на шум.
3. Реализованы все 5 паттернов проектирования (`Pipeline`, `Observer`, `Strategy`, `Adapter`, `Repository`), конфигурация Docker Compose и автотесты внутри контейнера (`6/6 PASSED`).
