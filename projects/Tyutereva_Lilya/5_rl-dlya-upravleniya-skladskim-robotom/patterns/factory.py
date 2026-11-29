import json
import os
from typing import Dict, List
from patterns.strategy import (
    GreedyManhattanBaselineStrategy,
    IPolicyStrategy,
    QLearningPolicyStrategy,
    RandomPolicyBaselineStrategy,
    SafetyFirstRewardStrategy,
    TimeOptimalRewardStrategy,
)
from simulator.warehouse_env import WarehouseEnv


class AgentFactory:
    """Паттерн Factory: создаёт RL-политики (Q-Learning / PPO-совместимую обёртку / Baselines)."""

    @staticmethod
    def create_policy(kind: str, policy_path: str = "") -> IPolicyStrategy:
        if kind == "random":
            return RandomPolicyBaselineStrategy()
        if kind == "greedy_baseline":
            return GreedyManhattanBaselineStrategy()
        if kind in ("q_learning", "ppo"):
            if not policy_path:
                policy_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "rl",
                    "q_policy.json",
                )
            if not os.path.exists(policy_path):
                from rl.trainer import train_and_evaluate
                train_and_evaluate()
            with open(policy_path, "r", encoding="utf-8") as f:
                q_table: Dict[str, List[float]] = json.load(f)
            return QLearningPolicyStrategy(q_table)
        raise ValueError(f"Unknown policy type: {kind}")


class WarehouseLayoutFactory:
    """Паттерн Factory: создаёт конфигурации складских сцен."""

    @staticmethod
    def create_env(layout: str = "standard", reward_mode: str = "time_optimal") -> WarehouseEnv:
        reward_strat = (
            SafetyFirstRewardStrategy() if reward_mode == "safety_first" else TimeOptimalRewardStrategy()
        )
        if layout == "dense":
            racks = {
                (1, 1), (1, 2), (2, 2), (3, 2),
                (1, 5), (2, 5), (3, 5), (5, 1),
                (5, 2), (5, 3), (5, 5), (6, 5), (6, 2),
            }
            return WarehouseEnv(grid_size=8, racks=racks, reward_strategy=reward_strat)
        return WarehouseEnv(grid_size=8, reward_strategy=reward_strat)
