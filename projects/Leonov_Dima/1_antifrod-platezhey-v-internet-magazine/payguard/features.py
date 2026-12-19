"""Онлайн-признаки транзакции по истории пользователя (feature cache в Redis)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

FEATURES = ["amount_log", "amount_to_avg", "hour", "is_night", "new_device", "foreign_ip", "country_mismatch",
            "tx_count", "tx_last_10m", "sec_since_prev", "amount_sum_1h", "distinct_devices", "cat_gift_cards",
            "cat_electronics", "pay_wallet", "small_amount"]


@dataclass
class UserState:
    """Агрегаты пользователя, хранятся в Redis (хэш user:{id})."""
    tx_count: int = 0
    amount_sum: float = 0.0
    devices: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    recent: list[tuple[float, float]] = field(default_factory=list)  # (unix_ts, amount) за последний час

    @property
    def avg(self) -> float:
        return self.amount_sum / self.tx_count if self.tx_count else 0.0

    def update(self, tx: dict) -> None:
        ts = datetime.fromisoformat(tx["ts"]).timestamp()
        self.tx_count += 1
        self.amount_sum += tx["amount"]
        if tx["device_id"] not in self.devices:
            self.devices = (self.devices + [tx["device_id"]])[-10:]
        if tx["ip_country"] not in self.countries:
            self.countries = (self.countries + [tx["ip_country"]])[-10:]
        self.recent = [(t, a) for t, a in self.recent if ts - t < 3600] + [(ts, tx["amount"])]


def build_features(tx: dict, st: UserState) -> dict[str, float]:
    ts = datetime.fromisoformat(tx["ts"])
    now = ts.timestamp()
    avg = st.avg or 3000.0
    prev = max((t for t, _ in st.recent), default=None)
    return {
        "amount_log": math.log1p(tx["amount"]),
        "amount_to_avg": tx["amount"] / avg,
        "hour": ts.hour,
        "is_night": float(ts.hour < 6),
        "new_device": float(st.tx_count > 0 and tx["device_id"] not in st.devices),
        "foreign_ip": float(st.tx_count > 0 and tx["ip_country"] not in st.countries),
        "country_mismatch": float(tx["ip_country"] != tx["billing_country"]),
        "tx_count": float(st.tx_count),
        "tx_last_10m": float(sum(1 for t, _ in st.recent if now - t < 600)),
        "sec_since_prev": float(min(now - prev, 86400) if prev else 86400),
        "amount_sum_1h": float(sum(a for t, a in st.recent if now - t < 3600)),
        "distinct_devices": float(len(st.devices)),
        "cat_gift_cards": float(tx["merchant_category"] == "gift_cards"),
        "cat_electronics": float(tx["merchant_category"] == "electronics"),
        "pay_wallet": float(tx["payment_method"] == "wallet"),
        "small_amount": float(tx["amount"] < 100),
    }
