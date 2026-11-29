import os
from typing import List, Tuple
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from simulator.warehouse_env import WarehouseEnv


def render_trajectory_png(env: WarehouseEnv, trajectory: List[Tuple[int, int]], out_path: str) -> str:
    """Рендерит карту склада, стеллажи, зоны погрузки/выгрузки и оптимальный маршрут робота в PNG."""
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    fig, ax = plt.subplots(figsize=(6.4, 6.4))
    n = env.grid_size

    ax.set_xlim(0, n)
    ax.set_ylim(0, n)
    ax.set_xticks(range(n + 1))
    ax.set_yticks(range(n + 1))
    ax.grid(True, color="#cccccc", linewidth=0.8)
    ax.invert_yaxis()

    # Стеллажи
    for (r, c) in env.racks:
        ax.add_patch(Rectangle((c, r), 1, 1, facecolor="#4a5568", edgecolor="#2d3748"))
        ax.text(c + 0.5, r + 0.5, "RACK", color="white", ha="center", va="center", fontsize=7, fontweight="bold")

    # Старт, Погрузка, Доставка
    sr, sc = env.start_pos
    pr, pc = env.pickup_pos
    dr, dc = env.dropoff_pos
    ax.add_patch(Rectangle((sc, sr), 1, 1, facecolor="#bee3f8", edgecolor="#3182ce"))
    ax.text(sc + 0.5, sr + 0.5, "START", ha="center", va="center", fontsize=7, fontweight="bold")

    ax.add_patch(Rectangle((pc, pr), 1, 1, facecolor="#fefcbf", edgecolor="#d69e2e"))
    ax.text(pc + 0.5, pr + 0.5, "PICKUP", ha="center", va="center", fontsize=7, fontweight="bold")

    ax.add_patch(Rectangle((dc, dr), 1, 1, facecolor="#c6f6d5", edgecolor="#2f855a"))
    ax.text(dc + 0.5, dr + 0.5, "DROP", ha="center", va="center", fontsize=7, fontweight="bold")

    # Маршрут робота
    if trajectory:
        xs = [c + 0.5 for (_, c) in trajectory]
        ys = [r + 0.5 for (r, _) in trajectory]
        ax.plot(xs, ys, color="#e53e3e", linewidth=2.5, marker="o", markersize=4, label="RL Robot Path")

    ax.set_title(f"Warehouse Robot Trajectory ({len(trajectory) - 1} steps)")
    ax.legend(loc="lower left")
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path
