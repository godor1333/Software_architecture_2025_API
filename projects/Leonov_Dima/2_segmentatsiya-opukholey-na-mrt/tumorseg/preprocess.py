"""Pipeline предобработки: каждая стадия — функция Volume → Volume, порядок задаётся списком."""
from __future__ import annotations

from typing import Callable

import numpy as np

from .io import Volume

Stage = Callable[[Volume], Volume]


def brain_mask(v: np.ndarray) -> np.ndarray:
    thr = np.percentile(v, 50) * 0.5 + np.percentile(v, 99) * 0.05
    return v > max(thr, 1e-6)


def normalize(vol: Volume) -> Volume:
    """z-score по воксельным значениям мозга: убирает различия шкалы между сканерами."""
    m = brain_mask(vol.data)
    mu, sd = vol.data[m].mean(), vol.data[m].std() + 1e-6
    out = np.where(m, (vol.data - mu) / sd, -3.0).astype(np.float32)
    return Volume(np.clip(out, -3, 6), vol.spacing)


def pad_to_multiple(vol: Volume, k: int = 16) -> Volume:
    x, y = vol.data.shape[:2]
    px, py = (-x) % k, (-y) % k
    return Volume(np.pad(vol.data, ((0, px), (0, py), (0, 0)), constant_values=-3.0), vol.spacing)


class Pipeline:
    def __init__(self, stages: list[Stage] | None = None) -> None:
        self.stages = stages or [normalize, pad_to_multiple]

    def __call__(self, vol: Volume) -> Volume:
        for st in self.stages:
            vol = st(vol)
        return vol
