from abc import ABC, abstractmethod
from typing import Any, Dict, List
from config import settings
from models import TelemetryEvent


class ITelemetryObserver(ABC):
    """Паттерн Observer: подписчик на поток телеметрии складского робота."""

    @abstractmethod
    def on_step(self, event: TelemetryEvent) -> None:
        pass


class KafkaTelemetryObserver(ITelemetryObserver):
    """Публикует шаг телеметрии в Kafka-топик robot.telemetry."""

    def __init__(self) -> None:
        self.published: List[Dict[str, Any]] = []

    def on_step(self, event: TelemetryEvent) -> None:
        self.published.append({
            "topic": settings.kafka_topic_telemetry,
            "payload": event.model_dump(),
        })


class CollisionAlertObserver(ITelemetryObserver):
    """Фиксирует инциденты столкновений со стеллажами или погрузчиком."""

    def __init__(self) -> None:
        self.collision_alerts: List[TelemetryEvent] = []

    def on_step(self, event: TelemetryEvent) -> None:
        if event.collision:
            self.collision_alerts.append(event)


class TelemetrySubject:
    def __init__(self) -> None:
        self._observers: List[ITelemetryObserver] = []

    def attach(self, obs: ITelemetryObserver) -> None:
        self._observers.append(obs)

    def notify(self, event: TelemetryEvent) -> None:
        for obs in self._observers:
            obs.on_step(event)
