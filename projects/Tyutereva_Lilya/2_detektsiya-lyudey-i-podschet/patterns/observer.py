from abc import ABC, abstractmethod
from typing import List
from config import settings
from models import FrameProcessingResult, OccupancyAlert
from patterns.repository import ICountingRepository


class ICountingObserver(ABC):
    """Паттерн Observer: подписчик на события подсчёта посетителей."""

    @abstractmethod
    def on_frame_counted(self, result: FrameProcessingResult) -> None:
        pass


class OvercrowdingAlertObserver(ICountingObserver):
    """Генерирует алерт при превышении порога одновременного числа посетителей в торговом зале."""

    def __init__(self, repository: ICountingRepository, threshold: int = settings.max_store_occupancy_alert) -> None:
        self.repository = repository
        self.threshold = threshold

    def on_frame_counted(self, result: FrameProcessingResult) -> None:
        if result.current_occupancy >= self.threshold:
            alert = OccupancyAlert(
                camera_id=result.camera_id,
                current_occupancy=result.current_occupancy,
                threshold=self.threshold,
                message=f"Перегрузка зала на камере {result.camera_id}: {result.current_occupancy} чел. (порог {self.threshold})",
            )
            self.repository.save_alert(alert)


class OccupancySubject:
    """Субъект публикации событий обновления загрузки магазина."""

    def __init__(self) -> None:
        self._observers: List[ICountingObserver] = []

    def attach(self, observer: ICountingObserver) -> None:
        self._observers.append(observer)

    def notify(self, result: FrameProcessingResult) -> None:
        for obs in self._observers:
            obs.on_frame_counted(result)
