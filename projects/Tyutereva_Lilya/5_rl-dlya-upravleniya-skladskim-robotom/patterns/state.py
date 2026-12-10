from abc import ABC, abstractmethod
from models import RobotOperationalState


class IRobotState(ABC):
    """Паттерн State: поведенческое состояние складского робота."""

    @property
    @abstractmethod
    def name(self) -> RobotOperationalState:
        pass

    @abstractmethod
    def next_state(self, carrying: bool, collision: bool, delivered: bool) -> "IRobotState":
        pass


class IdleState(IRobotState):
    @property
    def name(self) -> RobotOperationalState:
        return RobotOperationalState.IDLE

    def next_state(self, carrying: bool, collision: bool, delivered: bool) -> IRobotState:
        if delivered:
            return DeliveredState()
        if collision:
            return AvoidObstacleState()
        return CarryingCargoState() if carrying else NavigatingToPickupState()


class NavigatingToPickupState(IRobotState):
    @property
    def name(self) -> RobotOperationalState:
        return RobotOperationalState.NAVIGATING_TO_PICKUP

    def next_state(self, carrying: bool, collision: bool, delivered: bool) -> IRobotState:
        if delivered:
            return DeliveredState()
        if collision:
            return AvoidObstacleState()
        if carrying:
            return CarryingCargoState()
        return self


class CarryingCargoState(IRobotState):
    @property
    def name(self) -> RobotOperationalState:
        return RobotOperationalState.CARRYING_TO_DROPOFF

    def next_state(self, carrying: bool, collision: bool, delivered: bool) -> IRobotState:
        if delivered:
            return DeliveredState()
        if collision:
            return AvoidObstacleState()
        return self


class AvoidObstacleState(IRobotState):
    @property
    def name(self) -> RobotOperationalState:
        return RobotOperationalState.AVOIDING_OBSTACLE

    def next_state(self, carrying: bool, collision: bool, delivered: bool) -> IRobotState:
        if delivered:
            return DeliveredState()
        if collision:
            return self
        return CarryingCargoState() if carrying else NavigatingToPickupState()


class DeliveredState(IRobotState):
    @property
    def name(self) -> RobotOperationalState:
        return RobotOperationalState.DELIVERED

    def next_state(self, carrying: bool, collision: bool, delivered: bool) -> IRobotState:
        return self
