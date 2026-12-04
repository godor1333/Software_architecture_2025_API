"""Strategy: модели вероятности отказа в ближайшие 24 ч по вектору признаков окна."""
from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from pathlib import Path

import numpy as np

from .features import FEATURES

MODELS = Path(__file__).resolve().parent.parent / "models"


class FailureModel(ABC):
    name = "base"

    @abstractmethod
    def predict(self, rows: list[dict[str, float]]) -> list[float]: ...


class ThresholdRule(FailureModel):
    """Baseline, как в типовой SCADA: тревога, если вибрация выше базовой линии в k раз (плавная шкала 0..1)."""
    name = "vibration_threshold"

    def __init__(self, k: float = 1.6) -> None:
        self.k = k

    def predict(self, rows):
        return [float(np.clip((r["vib_vs_baseline"] - 1) / (self.k - 1) * 0.5, 0, 1)) for r in rows]


class XGBoostModel(FailureModel):
    name = "xgboost"

    def __init__(self, path: str | Path | None = None) -> None:
        import xgboost as xgb

        path = Path(path or MODELS / "xgb_failure.json")
        self.bst = xgb.Booster()
        self.bst.load_model(str(path))
        meta = json.loads((MODELS / "model_meta.json").read_text()) if (MODELS / "model_meta.json").exists() else {}
        self.threshold = meta.get("threshold", 0.5)

    def predict(self, rows):
        import xgboost as xgb

        X = np.array([[r[f] for f in FEATURES] for r in rows], dtype=np.float32)
        return [float(p) for p in self.bst.predict(xgb.DMatrix(X, feature_names=FEATURES))]


def make_model(name: str | None = None) -> FailureModel:
    name = name or os.getenv("FAILURE_MODEL", "xgboost")
    if name == "xgboost" and (MODELS / "xgb_failure.json").exists():
        return XGBoostModel()
    return ThresholdRule()
