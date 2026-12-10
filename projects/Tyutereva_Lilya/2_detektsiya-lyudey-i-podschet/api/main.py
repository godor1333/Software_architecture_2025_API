from typing import List
import cv2
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
import numpy as np

from config import settings
from cv.detector import synthesize_store_frame
from models import FrameProcessingResult, OccupancyAlert, OccupancyAnalytics
from patterns.adapter import KafkaFootfallAdapter, MinIOLocalFallbackAdapter
from patterns.observer import OccupancySubject, OvercrowdingAlertObserver
from patterns.pipeline import VideoCountingPipeline
from patterns.repository import InMemoryCountingRepository
from patterns.strategy import IDetectionStrategy, MOG2BaselineStrategy, YOLOv8PersonStrategy

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Сервис видеоаналитики магазина: детекция людей, трекинг пересечений линии и статистика загрузки",
)

repository = InMemoryCountingRepository()
storage_adapter = MinIOLocalFallbackAdapter(settings.minio_endpoint, settings.minio_bucket)
kafka_adapter = KafkaFootfallAdapter(settings.kafka_bootstrap_servers)
subject = OccupancySubject()
subject.attach(OvercrowdingAlertObserver(repository, threshold=settings.max_store_occupancy_alert))

active_strategy_name = "yolov8"
strategy: IDetectionStrategy = YOLOv8PersonStrategy()
pipeline = VideoCountingPipeline(
    strategy=strategy,
    storage_adapter=storage_adapter,
    kafka_adapter=kafka_adapter,
    repository=repository,
    subject=subject,
)
_frame_counters: dict = {}


@app.post("/api/v1/frames/process", response_model=FrameProcessingResult, tags=["CV Ingestion"])
async def process_uploaded_frame(
    camera_id: str = Query("cam_entrance_01"),
    save_annotated: bool = Query(True),
    file: UploadFile = File(...),
):
    """Принимает кадр с камеры магазина (JPEG/PNG), детектирует людей и обновляет счётчики входов/выходов."""
    raw_bytes = await file.read()
    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        raise HTTPException(status_code=400, detail="Invalid image file")

    idx = _frame_counters.get(camera_id, 0) + 1
    _frame_counters[camera_id] = idx
    return pipeline.run(camera_id=camera_id, frame_index=idx, raw_frame=frame, save_frame=save_annotated)


@app.post("/api/v1/streams/simulate", response_model=List[FrameProcessingResult], tags=["CV Ingestion"])
def simulate_camera_stream(camera_id: str = Query("cam_sim_01"), frames: int = Query(15, ge=5, le=40)):
    """Запускает синтетический видеопоток покупателей через входную линию и возвращает покадровую аналитику."""
    results: List[FrameProcessingResult] = []
    for t in range(frames):
        people = [(220, 140 + t * 14, 44, 94), (420, 160 + t * 10, 44, 94)]
        frame = synthesize_store_frame(people, settings.frame_width, settings.frame_height, settings.counting_line_y)
        idx = _frame_counters.get(camera_id, 0) + 1
        _frame_counters[camera_id] = idx
        res = pipeline.run(camera_id=camera_id, frame_index=idx, raw_frame=frame, save_frame=(t == frames // 2))
        results.append(res)
    return results


@app.get("/api/v1/analytics/occupancy", response_model=OccupancyAnalytics, tags=["Analytics"])
def get_occupancy_analytics():
    """Возвращает текущую загрузку магазина, число входов/выходов и пик посещаемости."""
    return repository.get_analytics()


@app.get("/api/v1/alerts", response_model=List[OccupancyAlert], tags=["Analytics"])
def get_occupancy_alerts(limit: int = Query(50, ge=1, le=200)):
    """Список алертов о перегрузке торгового зала."""
    return repository.get_alerts(limit=limit)


@app.post("/api/v1/strategy", tags=["Configuration"])
def switch_detector_strategy(mode: str = Query(..., pattern="^(yolov8|mog2_baseline)$")):
    """Переключение стратегии детекции людей на лету."""
    global active_strategy_name
    active_strategy_name = mode
    pipeline.strategy = YOLOv8PersonStrategy() if mode == "yolov8" else MOG2BaselineStrategy()
    return {"status": "ok", "active_strategy": active_strategy_name}


@app.get("/api/v1/health", tags=["System"])
def health_check():
    return {
        "status": "healthy",
        "service": settings.app_name,
        "detector_strategy": active_strategy_name,
        "counting_line_y": settings.counting_line_y,
    }
