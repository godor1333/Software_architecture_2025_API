"""PredictorService: показания станка → окно признаков (Pipeline) → модель (Strategy) → прогноз каждые N минут."""
from __future__ import annotations

from .features import WindowState
from .models import FailureModel

FIELDS = ("machine_id", "ts", "temperature", "vibration", "load", "rpm", "current")


class PredictorService:
    def __init__(self, model: FailureModel, every_n: int = 10) -> None:
        self.model, self.every_n = model, every_n
        self.windows: dict[str, WindowState] = {}

    def add(self, rec: dict) -> dict | None:
        miss = [f for f in FIELDS if f not in rec]
        if miss:
            raise ValueError(f"missing {miss}")
        st = self.windows.setdefault(rec["machine_id"], WindowState())
        st.add(rec)
        if not st.ready() or st.n % self.every_n:
            return None
        f = st.features()
        return {"machine_id": rec["machine_id"], "ts": rec["ts"], "probability": round(self.model.predict([f])[0], 4),
                "model": self.model.name, "features": {k: round(v, 4) for k, v in f.items()}}

    def predict_window(self, records: list[dict]) -> dict:
        """Синхронный прогноз по переданному окну (≥ 60 показаний одного станка)."""
        if len(records) < 60:
            raise ValueError("need at least 60 readings (1 hour)")
        st = WindowState()
        for r in sorted(records, key=lambda x: x["ts"]):
            st.add(r)
        f = st.features()
        return {"machine_id": records[0]["machine_id"], "probability": round(self.model.predict([f])[0], 4),
                "model": self.model.name, "features": {k: round(v, 4) for k, v in f.items()}}
