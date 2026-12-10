import json
import os
from typing import Dict, List
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from config import settings
from patterns.strategy import (
    GreedyManhattanBaselineStrategy,
    QLearningPolicyStrategy,
    RandomPolicyBaselineStrategy,
    TimeOptimalRewardStrategy,
)
from simulator.renderer import render_trajectory_png
from simulator.warehouse_env import WarehouseEnv


def evaluate_policy(env: WarehouseEnv, policy, episodes: int = 30) -> Dict:
    successes = 0
    steps_list: List[int] = []
    rewards_list: List[float] = []
    collisions_list: List[int] = []
    sample_traj = []

    for ep in range(episodes):
        _, info = env.reset(seed=100 + ep)
        traj = [env.robot_pos]
        total_r = 0.0
        delivered = False
        for _ in range(env.max_steps):
            action, _ = policy.select_action(info["state_key"], env)
            _, r, term, trunc, info = env.step(action)
            total_r += r
            traj.append(env.robot_pos)
            if term:
                delivered = True
                break
            if trunc:
                break
        if delivered:
            successes += 1
        steps_list.append(env.step_count)
        rewards_list.append(total_r)
        collisions_list.append(env.collisions)
        if ep == 0:
            sample_traj = traj

    return {
        "success_rate": round(successes / max(1, episodes), 4),
        "avg_steps": round(float(np.mean(steps_list)), 2),
        "avg_reward": round(float(np.mean(rewards_list)), 2),
        "avg_collisions": round(float(np.mean(collisions_list)), 2),
        "sample_trajectory": sample_traj,
    }


def train_and_evaluate(episodes: int = settings.train_episodes) -> Dict:
    env = WarehouseEnv(
        grid_size=settings.grid_size,
        max_steps=settings.max_episode_steps,
        reward_strategy=TimeOptimalRewardStrategy(),
    )
    rng = np.random.default_rng(42)
    q_table: Dict[str, List[float]] = {}

    alpha = 0.25
    gamma = 0.96
    eps_start, eps_end = 1.0, 0.04

    ep_rewards: List[float] = []
    ep_steps: List[int] = []

    for ep in range(episodes):
        eps = eps_end + (eps_start - eps_end) * max(0.0, 1.0 - ep / (0.8 * episodes))
        _, info = env.reset()
        state_key = str(info["state_key"])
        total_r = 0.0

        for _ in range(env.max_steps):
            q_vals = q_table.setdefault(state_key, [0.0, 0.0, 0.0, 0.0])
            if rng.random() < eps:
                action = int(rng.integers(0, 4))
            else:
                max_q = max(q_vals)
                best_actions = [i for i, v in enumerate(q_vals) if v == max_q]
                action = int(rng.choice(best_actions))

            _, r, term, trunc, next_info = env.step(action)
            next_key = str(next_info["state_key"])
            next_q = q_table.setdefault(next_key, [0.0, 0.0, 0.0, 0.0])

            target = r if term else r + gamma * max(next_q)
            q_vals[action] += alpha * (target - q_vals[action])

            state_key = next_key
            total_r += r
            if term or trunc:
                break

        ep_rewards.append(total_r)
        ep_steps.append(env.step_count)

    cur_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(cur_dir)
    policy_path = os.path.join(cur_dir, "q_policy.json")
    with open(policy_path, "w", encoding="utf-8") as f:
        json.dump(q_table, f, indent=2)

    rl_eval = evaluate_policy(env, QLearningPolicyStrategy(q_table), episodes=25)
    greedy_eval = evaluate_policy(env, GreedyManhattanBaselineStrategy(), episodes=25)
    random_eval = evaluate_policy(env, RandomPolicyBaselineStrategy(), episodes=25)

    fig_dir = os.path.join(project_dir, "reports", "figures")
    os.makedirs(fig_dir, exist_ok=True)
    render_trajectory_png(env, rl_eval["sample_trajectory"], os.path.join(fig_dir, "warehouse_route.png"))

    # Кривая обучения RL агента
    window = 50
    smooth_r = np.convolve(ep_rewards, np.ones(window) / window, mode="valid")
    smooth_s = np.convolve(ep_steps, np.ones(window) / window, mode="valid")

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    axes[0].plot(smooth_r, color="#2b6cb0", linewidth=2)
    axes[0].set_title("RL Training Curve: Episode Reward (MA-50)")
    axes[0].set_xlabel("Episode")
    axes[0].set_ylabel("Mean Reward")
    axes[0].grid(alpha=0.3)

    axes[1].plot(smooth_s, color="#2f855a", linewidth=2)
    axes[1].set_title("Delivery Time Optimization: Steps per Episode (MA-50)")
    axes[1].set_xlabel("Episode")
    axes[1].set_ylabel("Steps to Deliver")
    axes[1].grid(alpha=0.3)

    plt.tight_layout()
    plt.savefig(os.path.join(fig_dir, "training_curve.png"), dpi=150)
    plt.close(fig)

    metrics = {
        "train_episodes": episodes,
        "states_learned": len(q_table),
        "rl_q_learning": {k: v for k, v in rl_eval.items() if k != "sample_trajectory"},
        "greedy_baseline": {k: v for k, v in greedy_eval.items() if k != "sample_trajectory"},
        "random_baseline": {k: v for k, v in random_eval.items() if k != "sample_trajectory"},
    }
    with open(os.path.join(cur_dir, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    print("RL Training complete:", json.dumps(metrics, ensure_ascii=False, indent=2))
    return metrics


if __name__ == "__main__":
    train_and_evaluate()
