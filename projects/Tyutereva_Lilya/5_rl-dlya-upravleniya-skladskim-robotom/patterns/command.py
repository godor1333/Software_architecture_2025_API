from abc import ABC, abstractmethod
from typing import List, Tuple
from simulator.warehouse_env import WarehouseEnv


class IRobotCommand(ABC):
    """Паттерн Command: инкапсулирует управляющую команду перемещения робота."""

    @abstractmethod
    def execute(self, env: WarehouseEnv) -> Tuple[float, bool, bool, dict]:
        pass


class MoveRobotCommand(IRobotCommand):
    def __init__(self, action: int) -> None:
        self.action = action
        self.prev_pos: Tuple[int, int] = (0, 0)

    def execute(self, env: WarehouseEnv) -> Tuple[float, bool, bool, dict]:
        self.prev_pos = env.robot_pos
        _, reward, terminated, truncated, info = env.step(self.action)
        return reward, terminated, truncated, info


class CommandInvoker:
    """История и диспетчер команд робота с возможностью аудита траектории."""

    def __init__(self) -> None:
        self.history: List[int] = []

    def run_command(self, cmd: MoveRobotCommand, env: WarehouseEnv) -> Tuple[float, bool, bool, dict]:
        self.history.append(cmd.action)
        return cmd.execute(env)
