from dataclasses import dataclass, field
import time
import uuid
from typing import Dict, List
import numpy as np
from config import settings
from cv.detector import annotate_store_frame
from cv.preprocessor import FramePreprocessor
from cv.tracker import CentroidIoUTracker
from models import CrossingEvent, FrameProcessingResult, PersonDetection
from patterns.adapter import IFrameStorageAdapter, KafkaFootfallAdapter
from patterns.observer import OccupancySubject
from patterns.repository import ICountingRepository
from patterns.strategy import IDetectionStrategy


@dataclass
class PipelineContext:
    camera_id: str
    frame_index: int
    raw_frame: np.ndarray
    save_frame: bool = False
    processed_frame: np.ndarray = field(default=None)  # type: ignore
    detections: List[PersonDetection] = field(default_factory=list)
    crossings: List[CrossingEvent] = field(default_factory=list)
    saved_path: str = ""
    result: FrameProcessingResult = None  # type: ignore


class VideoCountingPipeline:
    """Паттерн Pipeline: многоэтапный конвейер обработки видеокадров магазина."""

    def __init__(
        self,
        strategy: IDetectionStrategy,
        storage_adapter: IFrameStorageAdapter,
        kafka_adapter: KafkaFootfallAdapter,
        repository: ICountingRepository,
        subject: OccupancySubject,
    ) -> None:
        self.preprocessor = FramePreprocessor((settings.frame_width, settings.frame_height))
        self.strategy = strategy
        self.storage_adapter = storage_adapter
        self.kafka_adapter = kafka_adapter
        self.repository = repository
        self.subject = subject
        self._trackers: Dict[str, CentroidIoUTracker] = {}

    def get_tracker(self, camera_id: str) -> CentroidIoUTracker:
        if camera_id not in self._trackers:
            self._trackers[camera_id] = CentroidIoUTracker(line_y=settings.counting_line_y)
        return self._trackers[camera_id]

    def run(self, camera_id: str, frame_index: int, raw_frame: np.ndarray, save_frame: bool = False) -> FrameProcessingResult:
        t0 = time.perf_counter()
        ctx = PipelineContext(camera_id=camera_id, frame_index=frame_index, raw_frame=raw_frame, save_frame=save_frame)

        # Stage 1: Preprocessing (Resize + CLAHE)
        ctx.processed_frame = self.preprocessor.process(ctx.raw_frame)

        # Stage 2: Person Detection (Strategy)
        ctx.detections = self.strategy.detect(ctx.processed_frame)

        # Stage 3: Multi-Object Tracking + Line Crossing Counting
        tracker = self.get_tracker(camera_id)
        ctx.detections, ctx.crossings = tracker.update(ctx.detections, camera_id=camera_id)

        # Stage 4: Annotation & MinIO Frame Persistence
        if save_frame:
            annotated = annotate_store_frame(
                ctx.processed_frame,
                ctx.detections,
                settings.counting_line_y,
                tracker.total_entered,
                tracker.total_exited,
                tracker.current_occupancy,
                ctx.crossings,
            )
            ctx.saved_path = self.storage_adapter.save_annotated_frame(camera_id, frame_index, annotated)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        res = FrameProcessingResult(
            frame_id=str(uuid.uuid4())[:8],
            camera_id=camera_id,
            frame_index=frame_index,
            people_detected=len(ctx.detections),
            detections=ctx.detections,
            new_crossings=ctx.crossings,
            current_occupancy=tracker.current_occupancy,
            total_entered=tracker.total_entered,
            total_exited=tracker.total_exited,
            annotated_frame_path=ctx.saved_path or None,
            processing_time_ms=elapsed_ms,
        )

        # Stage 5: Kafka Streaming + Repository + Observer Notifications
        for ev in ctx.crossings:
            self.kafka_adapter.publish(settings.kafka_topic_crossings, key=camera_id, payload=ev.model_dump())
        self.repository.record_frame(res)
        self.subject.notify(res)
        return res
