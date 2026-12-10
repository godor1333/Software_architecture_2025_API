import time
import uuid
from enum import Enum
from typing import List, Tuple
from pydantic import BaseModel, Field


class RobotAction(int, Enum):
    UP = 0
    DOWN = 1
    LEFT = 2
    RIGHT = 3


class RobotOperationalState(str, Enum):
    IDLE = "IDLE"
    NAVIGATING_TO_PICKUP = "NAVIGATING_TO_PICKUP"
    CARRYING_TO_DROPOFF = "CARRYING_TO_DROPOFF"
    AVOIDING_OBSTACLE = "AVOIDING_OBSTACLE"
    DELIVERED = "DELIVERED"


class PolicyActRequest(BaseModel):
    robot_x: int
    robot_y: int
    carrying: bool = False
    dynamic_x: int = 3
    dynamic_y: int = 4
    strategy: str = "q_learning"


class PolicyActResponse(BaseModel):
    action: int
    action_name: str
    operational_state: RobotOperationalState
    q_values: List[float] = []


class TelemetryEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    step: int
    robot_pos: Tuple[int, int]
    action: str
    reward: float
    carrying: bool
    operational_state: RobotOperationalState
    collision: bool = False
    timestamp: float = Field(default_factory=time.time)


class EpisodeRunResponse(BaseModel):
    policy_name: str
    delivered: bool
    steps_taken: int
    total_reward: float
    collisions: int
    trajectory: List[Tuple[int, int]]
    final_state: RobotOperationalState
