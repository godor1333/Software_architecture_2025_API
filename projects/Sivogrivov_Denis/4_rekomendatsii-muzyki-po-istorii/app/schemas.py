from datetime import datetime, timezone
from uuid import UUID, uuid4
from pydantic import BaseModel, Field, field_validator
class ListeningEvent(BaseModel):
    event_id: UUID=Field(default_factory=uuid4)
    user_id: int=Field(gt=0,le=2147483647)
    track_id: int=Field(gt=0,le=2147483647)
    listened_sec: int=Field(ge=1,le=86400)
    event_time: datetime=Field(default_factory=lambda:datetime.now(timezone.utc))
    @field_validator('event_time')
    @classmethod
    def timezone_required(cls,value):
        if value.tzinfo is None: raise ValueError('Timezone required')
        return value

class HealthResponse(BaseModel):
    status: str
    database: str

class EventAccepted(BaseModel):
    status: str
    event_id: UUID

class Track(BaseModel):
    track_id: int
    title: str
    artist: str
    genre: str
    duration_sec: int

class RankedTrack(Track):
    score: float
    rank: int

class RecommendationResponse(BaseModel):
    user_id: int
    algorithm: str
    model_version: str
    cached: bool
    items: list[RankedTrack]

class HistoryItem(ListeningEvent):
    title: str
    genre: str

class GenreCount(BaseModel):
    genre: str
    count: int

class AnalyticsResponse(BaseModel):
    events: int
    users: int
    tracks: int
    heard_tracks: int
    genres: list[GenreCount]

class RankingMetrics(BaseModel):
    precision_at_10: float
    recall_at_10: float
    ndcg_at_10: float
    coverage: float

class EvaluationResponse(BaseModel):
    seed: int
    users: int
    tracks: int
    events: int
    train: int
    test: int
    metrics: dict[str, RankingMetrics]
    loss: list[float]
    backend: str

class ErrorResponse(BaseModel):
    detail: str
