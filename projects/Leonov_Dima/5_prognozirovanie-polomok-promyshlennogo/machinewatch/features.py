"""Pipeline извлечения признаков: скользящие окна по каждому станку.

WindowState хранит последние 6 часов телеметрии станка (в памяти воркера; партиционирование Kafka по machine_id
гарантирует, что все показания станка попадают в один consumer). Признаки — статистики за 1 ч и 6 ч,
наклон (тренд) вибрации и температуры, отношение к собственной базовой линии станка (EWMA за длинный период),
нормировка вибрации на нагрузку (чтобы смена режима работы не считалась аномалией).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

FEATURES = ["vib_mean_1h", "vib_std_1h", "vib_max_1h", "vib_slope_6h", "vib_per_load_1h", "vib_vs_baseline",
            "temp_mean_1h", "temp_slope_6h", "temp_vs_baseline", "rpm_drop", "current_mean_1h", "current_vs_baseline",
            "load_mean_1h", "vib_p95_6h", "spikes_1h", "vib_6h_vs_baseline", "vib_1h_vs_6h", "temp_slope_1h"]
SIGNALS = ("temperature", "vibration", "load", "rpm", "current")


def _slope(y: np.ndarray) -> float:
    if len(y) < 10:
        return 0.0
    x = np.arange(len(y), dtype=np.float64)
    x -= x.mean()
    return float((x * (y - y.mean())).sum() / (x * x).sum() * 60)  # изменение за час


@dataclass
class WindowState:
    window_min: int = 360
    alpha: float = 1 / 4000  # EWMA базовой линии (~3 суток)
    buf: dict = field(default_factory=dict)
    baseline: dict = field(default_factory=dict)
    n: int = 0

    def __post_init__(self):
        self.buf = {s: deque(maxlen=self.window_min) for s in SIGNALS}

    def add(self, rec: dict) -> None:
        for s in SIGNALS:
            v = float(rec[s])
            self.buf[s].append(v)
            b = self.baseline.get(s)
            # базовая линия обновляется медленно и только «нормальными» значениями — иначе она «съедает» износ
            if b is None:
                self.baseline[s] = v
            elif s not in ("vibration", "temperature", "current") or v < b * 1.2:
                self.baseline[s] = b + self.alpha * (v - b)
        self.n += 1

    def ready(self, min_points: int = 60) -> bool:
        return self.n >= min_points

    def features(self) -> dict[str, float]:
        a = {s: np.fromiter(self.buf[s], float) for s in SIGNALS}
        h = {s: v[-60:] for s, v in a.items()}
        b = self.baseline
        vib_med = float(np.median(h["vibration"]))
        return {
            "vib_mean_1h": float(h["vibration"].mean()), "vib_std_1h": float(h["vibration"].std()),
            "vib_max_1h": float(h["vibration"].max()), "vib_slope_6h": _slope(a["vibration"]),
            "vib_per_load_1h": float(h["vibration"].mean() / max(h["load"].mean(), 5) * 100),
            "vib_vs_baseline": vib_med / max(b["vibration"], 1e-3),
            "temp_mean_1h": float(h["temperature"].mean()), "temp_slope_6h": _slope(a["temperature"]),
            "temp_vs_baseline": float(h["temperature"].mean() - b["temperature"]),
            "rpm_drop": float(1 - h["rpm"].mean() / max(b["rpm"], 1)),
            "current_mean_1h": float(h["current"].mean()), "current_vs_baseline": float(h["current"].mean() - b["current"]),
            "load_mean_1h": float(h["load"].mean()), "vib_p95_6h": float(np.percentile(a["vibration"], 95)),
            "spikes_1h": float((h["vibration"] > 2.5 * vib_med).sum()),
            "vib_6h_vs_baseline": float(np.median(a["vibration"]) / max(b["vibration"], 1e-3)),
            "vib_1h_vs_6h": vib_med / max(float(np.median(a["vibration"])), 1e-3),
            "temp_slope_1h": _slope(h["temperature"]),
        }
