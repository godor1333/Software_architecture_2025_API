import os
from pydantic import BaseModel


class Settings(BaseModel):
    app_name: str = "Store People Detection & Footfall Analytics Service"
    app_version: str = "2.0.0"
    environment: str = os.getenv("ENVIRONMENT", "development")

    host: str = os.getenv("API_HOST", "0.0.0.0")
    port: int = int(os.getenv("API_PORT", "8001"))

    base_dir: str = os.path.dirname(os.path.abspath(__file__))
    yolo_onnx_path: str = os.getenv(
        "YOLO_ONNX_PATH",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "models_weights", "yolov8n.onnx"),
    )
    sample_video_path: str = os.getenv(
        "SAMPLE_VIDEO_PATH",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "retail_entrance.mp4"),
    )

    # Video / Detection (720x404 real retail camera resolution)
    frame_width: int = 720
    frame_height: int = 404
    counting_line_y: int = 215
    confidence_threshold: float = 0.42
    nms_iou_threshold: float = 0.45
    max_store_occupancy_alert: int = 4

    # Kafka
    kafka_bootstrap_servers: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    kafka_topic_frames: str = "camera.frames.raw"
    kafka_topic_crossings: str = "store.crossing_events"
    kafka_topic_alerts: str = "store.occupancy_alerts"
    kafka_topic_dlq: str = "camera.dlq"

    # Storage
    postgres_dsn: str = os.getenv("POSTGRES_DSN", "postgresql://retail:retail@localhost:5432/footfall_db")
    minio_endpoint: str = os.getenv("MINIO_ENDPOINT", "localhost:9000")
    minio_bucket: str = "retail-camera-frames"
    local_frames_dir: str = os.path.join(os.path.dirname(os.path.abspath(__file__)), "storage_frames")


settings = Settings()
