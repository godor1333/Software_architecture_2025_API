from abc import ABC, abstractmethod
from typing import Dict, List, Tuple
import numpy as np
from simulator.warehouse_env import ACTION_DELTAS, WarehouseEnv


class IRewardStrategy(ABC):
    """Паттерн Strategy (Reward Shaping): расчёт вознаграждения агента."""

    @abstractmethod
    def compute_reward(self, collision: bool, picked_up: bool, delivered: bool, progress: int) -> float:
        pass


class TimeOptimalRewardStrategy(IRewardStrategy):
    """Минимизирует время доставки за счёт штрафа за каждый шаг и бонуса за приближение к цели."""

    def compute_reward(self, collision: bool, picked_up: bool, delivered: bool, progress: int) -> float:
        r = -0.35 + 0.25 * progress
        if collision:
            r -= 2.5
        if picked_up:
            r += 10.0
        if delivered:
            r += 30.0
        return float(r)


class SafetyFirstRewardStrategy(IRewardStrategy):
    """Усиленный штраф за столкновения со стеллажами и погрузчиками."""

    def compute_reward(self, collision: bool, picked_up: bool, delivered: bool, progress: int) -> float:
        r = -0.20 + 0.15 * progress
        if collision:
            r -= 6.0
        if picked_up:
            r += 8.0
        if delivered:
            r += 25.0
        return float(r)


class IPolicyStrategy(ABC):
    """Паттерн Strategy (Policy): выбор действия робота."""

    @abstractmethod
    def select_action(self, state_key: Tuple[int, int, int, int], env: WarehouseEnv) -> Tuple[int, List[float]]:
        pass


class QLearningPolicyStrategy(IPolicyStrategy):
    """Обученная RL-политика на основе Q-таблицы."""

    def __init__(self, q_table: Dict[str, List[float]]) -> None:
        self.q_table = q_table

    def select_action(self, state_key: Tuple[int, int, int, int], env: WarehouseEnv) -> Tuple[int, List[float]]:
        key = str(state_key)
        q_vals = self.q_table.get(key, [0.0, 0.0, 0.0, 0.0])
        return int(np.argmax(q_vals)), [round(float(v), 3) for v in q_vals]


class GreedyManhattanBaselineStrategy(IPolicyStrategy):
    """Эвристический baseline: жадный выбор шага к цели (без планирования обхода стеллажей)."""

    def select_action(self, state_key: Tuple[int, int, int, int], env: WarehouseEnv) -> Tuple[int, List[float]]:
        rx, ry, carrying, _ = state_key
        tx, ty = env.dropoff_pos if carrying else env.pickup_pos
        best_a = 0
        best_d = 10**9
        for a, (dr, dc) in ACTION_DELTAS.items():
            nr, nc = rx + dr, ry + dc
            if not (0 <= nr < env.grid_size and 0 <= nc < env.grid_size):
                continue
            d = abs(nr - tx) + abs(nc - ty)
            if d < best_d:
                best_d = d
                best_a = a
        return best_a, [0.0, 0.0, 0.0, 0.0]


class RandomPolicyBaselineStrategy(IPolicyStrategy):
    """Случайная политика (Random Baseline)."""

    def __init__(self, seed: int = 42) -> None:
        self.rng = np.random.default_rng(seed)

    def select_action(self, state_key: Tuple[int, int, int, int], env: WarehouseEnv) -> Tuple[int, List[float]]:
        return int(self.rng.integers(0, 4)), [0.25, 0.25, 0.25, 0.25]
