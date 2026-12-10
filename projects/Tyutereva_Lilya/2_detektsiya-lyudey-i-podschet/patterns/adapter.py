from abc import ABC, abstractmethod
import os
from typing import Any, Dict, List
import cv2
import numpy as np
from config import settings


class IFrameStorageAdapter(ABC):
    """Паттерн Adapter: интерфейс сохранения кадров (MinIO S3 / локальный диск)."""

    @abstractmethod
    def save_annotated_frame(self, camera_id: str, frame_index: int, image_bgr: np.ndarray) -> str:
        pass


class MinIOLocalFallbackAdapter(IFrameStorageAdapter):
    """Адаптер объектного хранилища MinIO с локальным fallback в storage_frames/."""

    def __init__(self, endpoint: str, bucket: str, local_dir: str = settings.local_frames_dir) -> None:
        self.endpoint = endpoint
        self.bucket = bucket
        self.local_dir = local_dir
        os.makedirs(self.local_dir, exist_ok=True)

    def save_annotated_frame(self, camera_id: str, frame_index: int, image_bgr: np.ndarray) -> str:
        filename = f"{camera_id}_frame_{frame_index:04d}.jpg"
        out_path = os.path.join(self.local_dir, filename)
        cv2.imwrite(out_path, image_bgr)
        return out_path


class KafkaFootfallAdapter:
    """Адаптер публикации событий входов/выходов в Apache Kafka."""

    def __init__(self, bootstrap_servers: str) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.events: List[Dict[str, Any]] = []

    def publish(self, topic: str, key: str, payload: Dict[str, Any]) -> None:
        self.events.append({"topic": topic, "key": key, "payload": payload})
