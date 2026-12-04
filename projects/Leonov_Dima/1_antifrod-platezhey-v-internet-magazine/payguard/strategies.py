"""Strategy: взаимозаменяемые модели скоринга с общим интерфейсом score(features) -> вероятность мошенничества."""
from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from pathlib import Path

import numpy as np

from .features import FEATURES


class ScoringStrategy(ABC):
    name = "base"

    @abstractmethod
    def score(self, feats: dict[str, float]) -> float: ...

    def score_batch(self, rows: list[dict[str, float]]) -> list[float]:
        return [self.score(r) for r in rows]


class RulesStrategy(ScoringStrategy):
    """Baseline и fallback: экспертные веса без ML (используется при открытом Circuit Breaker)."""
    name = "rules"
    W = {"new_device": 0.25, "foreign_ip": 0.25, "is_night": 0.1, "cat_gift_cards": 0.1, "pay_wallet": 0.05}

    def score(self, f: dict[str, float]) -> float:
        s = sum(w * f.get(k, 0) for k, w in self.W.items())
        s += 0.2 * min(f.get("amount_to_avg", 0) / 5, 1) + 0.25 * min(f.get("tx_last_10m", 0) / 5, 1)
        return float(min(s, 1.0))


class XGBoostStrategy(ScoringStrategy):
    name = "xgboost"

    def __init__(self, path: str | Path) -> None:
        import xgboost as xgb

        self.model = xgb.Booster()
        self.model.load_model(str(path))
        meta = Path(path).with_suffix(".json.meta")
        self.version = json.loads(meta.read_text())["version"] if meta.exists() else Path(path).stem

    def _matrix(self, rows):
        import xgboost as xgb

        return xgb.DMatrix(np.array([[r[k] for k in FEATURES] for r in rows], dtype=np.float32), feature_names=FEATURES)

    def score(self, f):
        return float(self.model.predict(self._matrix([f]))[0])

    def score_batch(self, rows):
        return [float(x) for x in self.model.predict(self._matrix(rows))]


def make_strategy(name: str | None = None) -> ScoringStrategy:
    name = name or os.getenv("SCORING_STRATEGY", "xgboost")
    if name == "xgboost":
        path = Path(os.getenv("MODEL_PATH", Path(__file__).resolve().parent.parent / "models" / "xgb_fraud.json"))
        if path.exists():
            return XGBoostStrategy(path)
    return RulesStrategy()
