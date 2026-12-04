"""Repository: хранилища за общими интерфейсами.

* FeatureStore — онлайн-состояние пользователей (Redis; in-memory для тестов);
* DecisionSink — аналитическое хранилище решений (ClickHouse; in-memory для тестов).
"""
from __future__ import annotations

import json
import os
import threading
from abc import ABC, abstractmethod
from dataclasses import asdict

from .features import UserState


class FeatureStore(ABC):
    @abstractmethod
    def get(self, user_id: str) -> UserState: ...

    @abstractmethod
    def put(self, user_id: str, st: UserState) -> None: ...


class InMemoryFeatureStore(FeatureStore):
    def __init__(self) -> None:
        self.d: dict[str, UserState] = {}

    def get(self, user_id):
        return self.d.get(user_id) or UserState()

    def put(self, user_id, st):
        self.d[user_id] = st


class RedisFeatureStore(FeatureStore):
    def __init__(self, url: str, ttl_days: int = 90) -> None:
        import redis

        self.r, self.ttl = redis.Redis.from_url(url, decode_responses=True), ttl_days * 86400

    def get(self, user_id):
        raw = self.r.get(f"user:{user_id}")
        if not raw:
            return UserState()
        d = json.loads(raw)
        d["recent"] = [tuple(x) for x in d["recent"]]
        return UserState(**d)

    def put(self, user_id, st):
        self.r.set(f"user:{user_id}", json.dumps(asdict(st)), ex=self.ttl)


class DecisionSink(ABC):
    @abstractmethod
    def write(self, rows: list[dict]) -> None: ...

    @abstractmethod
    def stats(self) -> dict: ...

    @abstractmethod
    def get(self, tx_id: str) -> dict | None: ...


class InMemorySink(DecisionSink):
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self._lock = threading.Lock()

    def write(self, rows):
        with self._lock:
            for r in rows:
                self.rows[r["tx_id"]] = r  # идемпотентно по tx_id

    def get(self, tx_id):
        return self.rows.get(tx_id)

    def stats(self):
        out: dict[str, dict] = {}
        for r in self.rows.values():
            s = out.setdefault(r["decision"], {"count": 0, "amount": 0.0})
            s["count"] += 1
            s["amount"] += r["amount"]
        return out


class ClickHouseSink(DecisionSink):
    COLS = ["tx_id", "user_id", "ts", "amount", "merchant_category", "ip_country", "device_id", "score", "decision",
            "decided_by", "model", "reasons"]

    def __init__(self, url: str) -> None:
        import clickhouse_connect
        from urllib.parse import urlparse

        u = urlparse(url)
        self.c = clickhouse_connect.get_client(host=u.hostname, port=u.port or 8123, username=u.username or "default",
                                               password=u.password or "", database=(u.path or "/default").strip("/"),
                                               settings={"async_insert": 1, "wait_for_async_insert": 0})

    def write(self, rows):
        from datetime import datetime

        data = [[r["tx_id"], r["user_id"], datetime.fromisoformat(r["ts"]), r["amount"], r["merchant_category"],
                 r["ip_country"], r["device_id"], r["score"], r["decision"], r["decided_by"], r["model"] or "",
                 "; ".join(r["reasons"])] for r in rows]
        self.c.insert("tx_decisions", data, column_names=self.COLS)

    def get(self, tx_id):
        res = self.c.query("SELECT * FROM tx_decisions FINAL WHERE tx_id = {t:String} LIMIT 1", parameters={"t": tx_id})
        return dict(zip(res.column_names, res.result_rows[0])) if res.result_rows else None

    def stats(self):
        res = self.c.query("SELECT decision, count(), sum(amount) FROM tx_decisions FINAL GROUP BY decision")
        return {d: {"count": c, "amount": float(a)} for d, c, a in res.result_rows}


def make_feature_store() -> FeatureStore:
    url = os.getenv("REDIS_URL")
    return RedisFeatureStore(url) if url else InMemoryFeatureStore()


def make_sink() -> DecisionSink:
    url = os.getenv("CLICKHOUSE_URL")
    return ClickHouseSink(url) if url else InMemorySink()
