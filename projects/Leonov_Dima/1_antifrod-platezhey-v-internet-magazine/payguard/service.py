"""ScoringService — общий код синхронного API и Kafka-воркера: признаки → цепочка правил → решение."""
from __future__ import annotations

import time
from dataclasses import asdict

from .chain import TxContext, build_chain
from .features import build_features
from .storage import FeatureStore
from .strategies import ScoringStrategy

REQUIRED = ["tx_id", "user_id", "ts", "amount", "merchant_category", "payment_method", "device_id", "ip", "ip_country",
            "billing_country"]


class ScoringService:
    def __init__(self, store: FeatureStore, strategy: ScoringStrategy, block: float = 0.85, review: float = 0.5) -> None:
        self.store, self.strategy = store, strategy
        self.chain = build_chain(strategy, block=block, review=review)

    def score(self, tx: dict, update_state: bool = True) -> dict:
        miss = [k for k in REQUIRED if k not in tx]
        if miss:
            raise ValueError(f"missing fields: {miss}")
        t0 = time.perf_counter()
        st = self.store.get(tx["user_id"])
        feats = build_features(tx, st)
        ctx = self.chain.handle(TxContext(tx, feats))
        if update_state:
            st.update(tx)
            self.store.put(tx["user_id"], st)
        return {"tx_id": tx["tx_id"], "user_id": tx["user_id"], "ts": tx["ts"], "amount": tx["amount"],
                "merchant_category": tx["merchant_category"], "ip_country": tx["ip_country"], "device_id": tx["device_id"],
                "score": round(float(ctx.score or 0), 4), "decision": ctx.decision, "decided_by": ctx.decided_by,
                "model": ctx.model, "reasons": ctx.reasons, "latency_ms": round((time.perf_counter() - t0) * 1000, 2)}
