"""Генератор синтетических транзакций интернет-магазина с разметкой мошенничества.

Моделируются клиенты с привычными устройствами, странами IP, временем покупок и средним чеком.
Мошеннические сценарии: кража карты (новое устройство + чужая страна + крупная сумма),
card testing (серия мелких платежей за минуты), account takeover (смена устройства и ночное время).
"""
from __future__ import annotations

import json
import random
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

COUNTRIES = ["RU", "RU", "RU", "RU", "KZ", "BY", "AM", "UZ"]
FOREIGN = ["NG", "BR", "VN", "ID", "US", "DE", "TR"]
CATEGORIES = ["electronics", "clothes", "food", "books", "gift_cards", "home", "beauty"]
PAY = ["card", "card", "card", "sbp", "wallet"]


@dataclass
class Transaction:
    tx_id: str
    user_id: str
    ts: str
    amount: float
    currency: str
    merchant_category: str
    payment_method: str
    device_id: str
    ip: str
    ip_country: str
    billing_country: str
    is_fraud: int = 0
    scenario: str = "normal"

    def as_event(self) -> dict:
        d = asdict(self)
        d.pop("is_fraud"), d.pop("scenario")
        return d


class Generator:
    def __init__(self, n_users: int = 2000, seed: int = 42) -> None:
        self.r = random.Random(seed)
        self.users = []
        for i in range(n_users):
            home = self.r.choice(COUNTRIES)
            self.users.append({"id": f"U{i:05d}", "home": home, "devices": [f"D{i:05d}-{k}" for k in range(self.r.randint(1, 2))],
                               "avg": self.r.lognormvariate(7.3, 0.7), "hour": self.r.randint(9, 22)})

    def _ip(self) -> str:
        return ".".join(str(self.r.randint(1, 254)) for _ in range(4))

    def normal(self, u: dict, t: datetime) -> Transaction:
        return Transaction(uuid.uuid4().hex[:16], u["id"], t.isoformat(), round(max(50, self.r.gauss(u["avg"], u["avg"] * 0.4)), 2), "RUB",
                           self.r.choice(CATEGORIES), self.r.choice(PAY), self.r.choice(u["devices"]), self._ip(), u["home"], u["home"])

    def stolen_card(self, u: dict, t: datetime) -> list[Transaction]:
        tx = self.normal(u, t)
        tx.amount = round(u["avg"] * self.r.uniform(1.2, 8), 2)
        if self.r.random() < 0.75:  # иногда мошенник работает с заражённого устройства жертвы
            tx.device_id = f"X{self.r.randint(0, 10**6)}"
        if self.r.random() < 0.45:  # часть мошенников ходит через прокси в стране жертвы
            tx.ip_country = self.r.choice(FOREIGN)
        tx.merchant_category = self.r.choice(["electronics", "gift_cards", "electronics", "home", "clothes"])
        tx.is_fraud, tx.scenario = 1, "stolen_card"
        return [tx]

    def card_testing(self, u: dict, t: datetime) -> list[Transaction]:
        dev, out = f"X{self.r.randint(0, 10**6)}", []
        for k in range(self.r.randint(2, 7)):
            tx = self.normal(u, t + timedelta(seconds=self.r.randint(15, 240) * (k + 1)))
            tx.amount, tx.device_id = round(self.r.uniform(1, 400), 2), dev
            tx.merchant_category = self.r.choice(["gift_cards", "food", "books"])
            tx.is_fraud, tx.scenario = 1, "card_testing"
            out.append(tx)
        return out

    def takeover(self, u: dict, t: datetime) -> list[Transaction]:
        tx = self.normal(u, t.replace(hour=self.r.choice([0, 1, 2, 3, 4, 5, 7, 22, 23])))
        tx.device_id = f"X{self.r.randint(0, 10**6)}" if self.r.random() < 0.6 else tx.device_id
        tx.amount, tx.payment_method = round(u["avg"] * self.r.uniform(0.8, 4), 2), self.r.choice(["wallet", "card", "sbp"])
        tx.is_fraud, tx.scenario = 1, "account_takeover"
        return [tx]

    def friendly(self, u: dict, t: datetime) -> list[Transaction]:
        """«Дружественное» мошенничество: покупка с привычного устройства, оспоренная позже. Почти не отличима от нормы."""
        tx = self.normal(u, t)
        tx.amount = round(u["avg"] * self.r.uniform(1, 3), 2)
        tx.is_fraud, tx.scenario = 1, "friendly_fraud"
        return [tx]

    def stream(self, n: int = 60000, fraud_rate: float = 0.02, start: datetime | None = None) -> list[Transaction]:
        t = start or datetime(2026, 10, 1)
        out: list[Transaction] = []
        while len(out) < n:
            t += timedelta(seconds=self.r.expovariate(1 / 40))
            u = self.r.choice(self.users)
            if self.r.random() < fraud_rate:
                out.extend(self.r.choices([self.stolen_card, self.card_testing, self.takeover, self.friendly], [4, 2, 3, 1])[0](u, t))
            else:
                tx = self.normal(u, t.replace(hour=min(23, max(0, int(self.r.gauss(u["hour"], 2))))))
                if self.r.random() < 0.10:  # легитимные «аномалии»: поездка, новый телефон — чтобы правила давали ложные срабатывания
                    tx.ip_country = self.r.choice(FOREIGN) if self.r.random() < 0.5 else tx.ip_country
                    tx.device_id = f"N{self.r.randint(0, 10**6)}" if self.r.random() < 0.6 else tx.device_id
                    tx.amount = round(tx.amount * self.r.uniform(1, 4), 2) if self.r.random() < 0.4 else tx.amount
                    if self.r.random() < 0.2:
                        tx.ts = t.replace(hour=self.r.choice([0, 1, 2, 23])).isoformat()
                out.append(tx)
        out.sort(key=lambda x: x.ts)
        return out[:n]


if __name__ == "__main__":
    import sys
    rows = Generator().stream(int(sys.argv[1]) if len(sys.argv) > 1 else 60000)
    with open("data/transactions.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(asdict(r)) + "\n")
    print(len(rows), "transactions,", sum(r.is_fraud for r in rows), "fraud")
