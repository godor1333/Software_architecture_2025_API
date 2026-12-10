from typing import Any, Dict, List, Optional, Set, Tuple
import numpy as np

try:
    import gymnasium as gym
    from gymnasium import spaces
    HAS_GYMNASIUM = True
except ImportError:
    HAS_GYMNASIUM = False

    class _FallbackDiscreteSpace:
        def __init__(self, n: int) -> None:
            self.n = n

        def sample(self) -> int:
            return int(np.random.randint(0, self.n))

    class _FallbackBoxSpace:
        def __init__(self, low: float, high: float, shape: Tuple[int, ...]) -> None:
            self.low = low
            self.high = high
            self.shape = shape

    class _GymFallbackEnv:
        pass

    class gym:  # type: ignore
        Env = _GymFallbackEnv

    class spaces:  # type: ignore
        Discrete = _FallbackDiscreteSpace
        Box = _FallbackBoxSpace


ACTION_DELTAS: Dict[int, Tuple[int, int]] = {
    0: (-1, 0),  # UP
    1: (1, 0),   # DOWN
    2: (0, -1),  # LEFT
    3: (0, 1),   # RIGHT
}


class WarehouseEnv(gym.Env):
    """2D симулятор складского робота со стеллажами, зоной погрузки, зоной доставки и динамическим погрузчиком."""

    metadata = {"render_modes": ["rgb_array"]}

    def __init__(
        self,
        grid_size: int = 8,
        racks: Optional[Set[Tuple[int, int]]] = None,
        pickup_pos: Tuple[int, int] = (0, 6),
        dropoff_pos: Tuple[int, int] = (7, 7),
        max_steps: int = 80,
        reward_strategy: Optional[Any] = None,
    ) -> None:
        super().__init__()
        self.grid_size = grid_size
        self.racks: Set[Tuple[int, int]] = racks or {
            (0, 3), (1, 3), (2, 3),
            (1, 5), (2, 5), (3, 5),
            (5, 1), (5, 2), (5, 3),
            (5, 5), (6, 5), (6, 7),
        }
        self.start_pos = (0, 0)
        self.pickup_pos = pickup_pos
        self.dropoff_pos = dropoff_pos
        self.max_steps = max_steps
        self.reward_strategy = reward_strategy

        self.action_space = spaces.Discrete(4)
        self.observation_space = spaces.Box(low=0.0, high=float(grid_size - 1), shape=(6,))

        self.robot_pos: Tuple[int, int] = self.start_pos
        self.carrying: bool = False
        self.step_count: int = 0
        self.collisions: int = 0
        # Динамическое препятствие (патрулирующий погрузчик в проходе row=4)
        self.dyn_path: List[Tuple[int, int]] = [(4, 1), (4, 2), (4, 3), (4, 4), (4, 5), (4, 4), (4, 3), (4, 2)]
        self.dyn_idx: int = 0

    @property
    def dynamic_pos(self) -> Tuple[int, int]:
        return self.dyn_path[self.dyn_idx % len(self.dyn_path)]

    def state_key(self) -> Tuple[int, int, int, int]:
        """Компактное дискретное состояние для табличного Q-Learning."""
        dx, dy = self.dynamic_pos
        near_dyn = 1 if abs(self.robot_pos[0] - dx) + abs(self.robot_pos[1] - dy) <= 2 else 0
        return (self.robot_pos[0], self.robot_pos[1], int(self.carrying), near_dyn)

    def _obs_vector(self) -> np.ndarray:
        dx, dy = self.dynamic_pos
        return np.array(
            [
                float(self.robot_pos[0]),
                float(self.robot_pos[1]),
                float(int(self.carrying)),
                float(dx),
                float(dy),
                float(self.step_count),
            ],
            dtype=np.float32,
        )

    def reset(self, seed: Optional[int] = None, options: Optional[dict] = None) -> Tuple[np.ndarray, dict]:
        if seed is not None:
            np.random.seed(seed)
        self.robot_pos = self.start_pos
        self.carrying = False
        self.step_count = 0
        self.collisions = 0
        self.dyn_idx = 0
        return self._obs_vector(), {"state_key": self.state_key()}

    def step(self, action: int) -> Tuple[np.ndarray, float, bool, bool, dict]:
        self.step_count += 1
        self.dyn_idx = (self.dyn_idx + 1) % len(self.dyn_path)

        target_before = self.dropoff_pos if self.carrying else self.pickup_pos
        dist_before = abs(self.robot_pos[0] - target_before[0]) + abs(self.robot_pos[1] - target_before[1])

        dr, dc = ACTION_DELTAS[int(action)]
        nr = self.robot_pos[0] + dr
        nc = self.robot_pos[1] + dc

        hit_wall = not (0 <= nr < self.grid_size and 0 <= nc < self.grid_size)
        hit_rack = (nr, nc) in self.racks
        hit_dyn = (nr, nc) == self.dynamic_pos
        collision = hit_wall or hit_rack or hit_dyn

        if not collision:
            self.robot_pos = (nr, nc)
        else:
            self.collisions += 1

        picked_up = False
        delivered = False
        if not self.carrying and self.robot_pos == self.pickup_pos:
            self.carrying = True
            picked_up = True
        elif self.carrying and self.robot_pos == self.dropoff_pos:
            delivered = True

        target_after = self.dropoff_pos if self.carrying else self.pickup_pos
        dist_after = abs(self.robot_pos[0] - target_after[0]) + abs(self.robot_pos[1] - target_after[1])

        if self.reward_strategy is not None:
            reward = self.reward_strategy.compute_reward(
                collision=collision,
                picked_up=picked_up,
                delivered=delivered,
                progress=(dist_before - dist_after),
            )
        else:
            reward = -0.25 + 0.15 * (dist_before - dist_after)
            if collision:
                reward -= 2.5
            if picked_up:
                reward += 8.0
            if delivered:
                reward += 25.0

        terminated = delivered
        truncated = self.step_count >= self.max_steps
        info = {
            "collision": collision,
            "picked_up": picked_up,
            "delivered": delivered,
            "carrying": self.carrying,
            "robot_pos": self.robot_pos,
            "state_key": self.state_key(),
        }
        return self._obs_vector(), float(reward), terminated, truncated, info
