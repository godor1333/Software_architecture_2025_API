import os
from typing import List
import cv2
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
import numpy as np

from config import settings
from models import FrameProcessingResult, OccupancyAlert, OccupancyAnalytics
from patterns.adapter import KafkaFootfallAdapter, MinIOLocalFallbackAdapter
from patterns.observer import OccupancySubject, OvercrowdingAlertObserver
from patterns.pipeline import VideoCountingPipeline
from patterns.repository import InMemoryCountingRepository
from patterns.strategy import IDetectionStrategy, MOG2BaselineStrategy, YOLOv8OnnxStrategy

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Сервис видеоаналитики магазина на базе YOLOv8n + IoU/Centroid трекера и подсчёта посетителей",
)

repository = InMemoryCountingRepository()
storage_adapter = MinIOLocalFallbackAdapter(settings.minio_endpoint, settings.minio_bucket)
kafka_adapter = KafkaFootfallAdapter(settings.kafka_bootstrap_servers)
subject = OccupancySubject()
subject.attach(OvercrowdingAlertObserver(repository, threshold=settings.max_store_occupancy_alert))

active_strategy_name = "yolov8n_onnx"
strategy: IDetectionStrategy = YOLOv8OnnxStrategy()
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
    camera_id: str = Query("cam_retail_01"),
    save_annotated: bool = Query(True),
    file: UploadFile = File(...),
):
    """Принимает реальный кадр с камеры магазина (JPEG/PNG), запускает YOLOv8n и трекер."""
    raw_bytes = await file.read()
    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        raise HTTPException(status_code=400, detail="Invalid image file")

    idx = _frame_counters.get(camera_id, 0) + 1
    _frame_counters[camera_id] = idx
    return pipeline.run(camera_id=camera_id, frame_index=idx, raw_frame=frame, save_frame=save_annotated)


@app.post("/api/v1/videos/process", response_model=List[FrameProcessingResult], tags=["CV Ingestion"])
def process_store_video(
    camera_id: str = Query("cam_retail_main"),
    start_frame: int = Query(1100, ge=0),
    max_frames: int = Query(25, ge=5, le=120),
    stride: int = Query(30, ge=1, le=60),
):
    """Обрабатывает реальный видеопоток data/retail_entrance.mp4 через YOLOv8n + IoU-трекер."""
    if not os.path.exists(settings.sample_video_path):
        raise HTTPException(status_code=404, detail="Sample video data/retail_entrance.mp4 not found")

    cap = cv2.VideoCapture(settings.sample_video_path)
    if not cap.isOpened():
        raise HTTPException(status_code=500, detail="Failed to open store video stream")

    pipeline.reset_camera(camera_id)
    results: List[FrameProcessingResult] = []
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
        processed = 0
        frame_no = start_frame
        while processed < max_frames:
            ret, frame = cap.read()
            if not ret:
                break
            if (frame_no - start_frame) % stride == 0:
                res = pipeline.run(
                    camera_id=camera_id,
                    frame_index=frame_no,
                    raw_frame=frame,
                    save_frame=(processed == max_frames // 2),
                )
                results.append(res)
                processed += 1
            frame_no += 1
    finally:
        cap.release()
    return results


@app.get("/api/v1/analytics/occupancy", response_model=OccupancyAnalytics, tags=["Analytics"])
def get_occupancy_analytics():
    """Возвращает текущую загрузку торгового зала, число входов/выходов и распределение по проходам."""
    return repository.get_analytics()


@app.get("/api/v1/alerts", response_model=List[OccupancyAlert], tags=["Analytics"])
def get_occupancy_alerts(limit: int = Query(50, ge=1, le=200)):
    """Список алертов о высокой загрузке торгового зала."""
    return repository.get_alerts(limit=limit)


@app.post("/api/v1/strategy", tags=["Configuration"])
def switch_detector_strategy(mode: str = Query(..., pattern="^(yolov8n_onnx|mog2_baseline)$")):
    """Переключение стратегии детекции людей на лету."""
    global active_strategy_name
    active_strategy_name = mode
    pipeline.strategy = YOLOv8OnnxStrategy() if mode == "yolov8n_onnx" else MOG2BaselineStrategy()
    return {"status": "ok", "active_strategy": active_strategy_name}


@app.get("/api/v1/health", tags=["System"])
def health_check():
    return {
        "status": "healthy",
        "service": settings.app_name,
        "detector_strategy": active_strategy_name,
        "yolo_weights_loaded": os.path.exists(settings.yolo_onnx_path),
        "counting_line_y": settings.counting_line_y,
    }
