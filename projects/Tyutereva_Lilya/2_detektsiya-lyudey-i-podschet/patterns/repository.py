from abc import ABC, abstractmethod
import threading
from typing import Dict, List
from models import CrossingDirection, CrossingEvent, FrameProcessingResult, OccupancyAlert, OccupancyAnalytics


class ICountingRepository(ABC):
    """Паттерн Repository: абстракция хранения статистики посещаемости и алертов."""

    @abstractmethod
    def record_frame(self, result: FrameProcessingResult) -> None:
        pass

    @abstractmethod
    def save_alert(self, alert: OccupancyAlert) -> None:
        pass

    @abstractmethod
    def get_alerts(self, limit: int = 50) -> List[OccupancyAlert]:
        pass

    @abstractmethod
    def get_analytics(self) -> OccupancyAnalytics:
        pass


class InMemoryCountingRepository(ICountingRepository):
    """In-Memory репозиторий статистики магазина (замена PostgreSQL при автономном запуске)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cameras: set = set()
        self._frames_count = 0
        self._total_entered = 0
        self._total_exited = 0
        self._current_occupancy = 0
        self._peak_occupancy = 0
        self._latencies: List[float] = []
        self._zone_counts: Dict[str, int] = {"entrance_outer": 0, "sales_floor": 0}
        self._crossings: List[CrossingEvent] = []
        self._alerts: List[OccupancyAlert] = []

    def record_frame(self, result: FrameProcessingResult) -> None:
        with self._lock:
            self._cameras.add(result.camera_id)
            self._frames_count += 1
            self._latencies.append(result.processing_time_ms)
            for ev in result.new_crossings:
                self._crossings.append(ev)
                if ev.direction == CrossingDirection.ENTER:
                    self._total_entered += 1
                else:
                    self._total_exited += 1
            self._current_occupancy = result.current_occupancy
            self._peak_occupancy = max(self._peak_occupancy, result.current_occupancy)
            self._zone_counts = {"entrance_outer": 0, "sales_floor": 0}
            for det in result.detections:
                self._zone_counts[det.zone] = self._zone_counts.get(det.zone, 0) + 1

    def save_alert(self, alert: OccupancyAlert) -> None:
        with self._lock:
            self._alerts.append(alert)

    def get_alerts(self, limit: int = 50) -> List[OccupancyAlert]:
        with self._lock:
            return list(reversed(self._alerts[-limit:]))

    def get_analytics(self) -> OccupancyAnalytics:
        with self._lock:
            avg_ms = round(sum(self._latencies) / len(self._latencies), 2) if self._latencies else 0.0
            return OccupancyAnalytics(
                active_cameras=len(self._cameras),
                total_frames_processed=self._frames_count,
                total_entered=self._total_entered,
                total_exited=self._total_exited,
                current_occupancy=self._current_occupancy,
                peak_occupancy=self._peak_occupancy,
                avg_processing_ms=avg_ms,
                zone_counts=dict(self._zone_counts),
                alerts_triggered=len(self._alerts),
            )
