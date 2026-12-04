"""Синтетическая телеметрия станков с деградацией и отказами.

Станок шлёт показания раз в минуту: температура подшипника (°C), вибрация RMS (мм/с), нагрузка (%), обороты (об/мин),
ток двигателя (А). Режимы работы (нагрузка) меняются по сменам — это «нормальные» колебания, которые не должны
вызывать тревогу. Перед отказом развивается износ: за 12–60 ч вибрация растёт экспоненциально, температура и ток —
медленнее; часть отказов «внезапные» (короткий предвестник ~2–4 ч) — их предсказать трудно. После отказа — ремонт
и сброс износа. Метка для обучения: отказ в ближайшие HORIZON_H часов.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

HORIZON_H = 24


@dataclass
class MachineSpec:
    machine_id: str
    kind: str
    base_temp: float
    base_vib: float
    nominal_rpm: float


KINDS = {"press": (55, 2.2, 900), "lathe": (48, 1.6, 1800), "pump": (62, 3.0, 2900), "mill": (52, 2.0, 1200)}


def fleet(n: int = 30, seed: int = 0) -> list[MachineSpec]:
    r = np.random.default_rng(seed)
    out = []
    for i in range(n):
        k = list(KINDS)[i % len(KINDS)]
        t, v, rpm = KINDS[k]
        out.append(MachineSpec(f"M{i:03d}", k, t + r.normal(0, 3), v * r.uniform(0.8, 1.2), rpm))
    return out


def simulate(spec: MachineSpec, minutes: int, seed: int, start_ts: float = 1_790_000_000.0, mtbf_h: float = 300.0):
    """Возвращает (records: list[dict], failure_minutes: list[int])."""
    r = np.random.default_rng(seed)
    recs, failures = [], []
    t = 0
    while t < minutes:
        ttf = int(r.exponential(mtbf_h) * 60) + 600
        sudden = r.random() < 0.25
        pre = int(r.uniform(2, 4) * 60) if sudden else int(r.uniform(12, 60) * 60)
        seg = min(ttf, minutes - t)
        for k in range(seg):
            m = t + k
            hour = (m // 60) % 24
            load = (75 if 8 <= hour < 20 else 45) + 10 * math.sin(m / 97) + r.normal(0, 4)
            wear = max(0.0, (k - (ttf - pre)) / pre) if k > ttf - pre else 0.0
            vib = spec.base_vib * (0.7 + load / 150) * (1 + 3.5 * wear ** 2) + r.normal(0, 0.15)
            temp = spec.base_temp + 0.18 * (load - 60) + 14 * wear ** 1.5 + r.normal(0, 0.6)
            rpm = spec.nominal_rpm * (1 - 0.04 * wear) + r.normal(0, 8)
            cur = 20 + 0.25 * load + 6 * wear + r.normal(0, 0.5)
            if r.random() < 0.0008:  # одиночные выбросы датчика
                vib *= 3
            recs.append({"machine_id": spec.machine_id, "ts": start_ts + m * 60, "temperature": round(temp, 2),
                         "vibration": round(max(vib, 0.05), 3), "load": round(min(max(load, 0), 100), 1),
                         "rpm": round(rpm, 1), "current": round(cur, 2)})
        t += seg
        if seg == ttf:
            failures.append(t)
            t += 240  # 4 часа ремонта без телеметрии
    return recs, failures


def label(recs: list[dict], failures: list[int], start_ts: float = 1_790_000_000.0, horizon_h: int = HORIZON_H) -> np.ndarray:
    ts = np.array([x["ts"] for x in recs])
    fail_ts = np.array([start_ts + f * 60 for f in failures])
    y = np.zeros(len(ts), dtype=np.int8)
    for f in fail_ts:
        y[(ts <= f) & (ts > f - horizon_h * 3600)] = 1
    return y
