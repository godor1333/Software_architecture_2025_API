import time
import uuid
from enum import Enum
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class CrossingDirection(str, Enum):
    ENTER = "ENTER"
    EXIT = "EXIT"


class PersonDetection(BaseModel):
    track_id: Optional[int] = None
    x_min: int
    y_min: int
    x_max: int
    y_max: int
    centroid_x: float
    centroid_y: float
    confidence: float = Field(..., ge=0.0, le=1.0)
    zone: str = "entrance"


class CrossingEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    camera_id: str
    track_id: int
    direction: CrossingDirection
    timestamp: float = Field(default_factory=time.time)


class FrameProcessingResult(BaseModel):
    frame_id: str
    camera_id: str
    frame_index: int
    people_detected: int
    detections: List[PersonDetection]
    new_crossings: List[CrossingEvent] = []
    current_occupancy: int
    total_entered: int
    total_exited: int
    annotated_frame_path: Optional[str] = None
    processing_time_ms: float = 0.0


class OccupancyAnalytics(BaseModel):
    active_cameras: int
    total_frames_processed: int
    total_entered: int
    total_exited: int
    current_occupancy: int
    peak_occupancy: int
    avg_processing_ms: float
    zone_counts: Dict[str, int] = {}
    alerts_triggered: int


class OccupancyAlert(BaseModel):
    alert_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    camera_id: str
    current_occupancy: int
    threshold: int
    message: str
    created_at: float = Field(default_factory=time.time)
