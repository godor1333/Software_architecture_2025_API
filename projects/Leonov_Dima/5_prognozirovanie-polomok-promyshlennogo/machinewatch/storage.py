"""Repository: телеметрия, прогнозы и тревоги в TimescaleDB (PostgreSQL + гипертаблицы) / в памяти для тестов."""
from __future__ import annotations

import json
import os
import threading
import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone


def _dt(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)


class Repository(ABC):
    @abstractmethod
    def write_telemetry(self, rows: list[dict]) -> None: ...

    @abstractmethod
    def write_prediction(self, p: dict) -> None: ...

    @abstractmethod
    def create_alert(self, a: dict) -> dict: ...

    @abstractmethod
    def ack_alert(self, alert_id: str, user: str) -> bool: ...

    @abstractmethod
    def alerts(self, status: str | None = None, machine_id: str | None = None, limit: int = 50) -> list[dict]: ...

    @abstractmethod
    def machine_health(self, machine_id: str) -> dict | None: ...

    @abstractmethod
    def machines(self) -> list[dict]: ...


class InMemoryRepo(Repository):
    def __init__(self) -> None:
        self.telemetry: list[dict] = []
        self.preds: dict[str, dict] = {}
        self.al: dict[str, dict] = {}
        self._lock = threading.Lock()

    def write_telemetry(self, rows):
        with self._lock:
            self.telemetry.extend(rows)

    def write_prediction(self, p):
        self.preds[p["machine_id"]] = p

    def create_alert(self, a):
        a = {"alert_id": uuid.uuid4().hex[:12], "status": "open", **a}
        self.al[a["alert_id"]] = a
        return a

    def ack_alert(self, alert_id, user):
        if alert_id not in self.al or self.al[alert_id]["status"] != "open":
            return False
        self.al[alert_id].update(status="acknowledged", ack_by=user)
        return True

    def alerts(self, status=None, machine_id=None, limit=50):
        r = [a for a in self.al.values() if (not status or a["status"] == status) and (not machine_id or a["machine_id"] == machine_id)]
        return r[-limit:]

    def machine_health(self, machine_id):
        return self.preds.get(machine_id)

    def machines(self):
        return sorted(self.preds.values(), key=lambda p: -p["probability"])


class TimescaleRepo(Repository):
    def __init__(self, dsn: str) -> None:
        from psycopg_pool import ConnectionPool

        self.pool = ConnectionPool(dsn, min_size=1, max_size=int(os.getenv("DB_POOL_SIZE", 5)), kwargs={"autocommit": True},
                                   open=True, timeout=30)

    def write_telemetry(self, rows):
        with self.pool.connection() as c, c.cursor() as cur:
            with cur.copy("COPY telemetry (ts, machine_id, temperature, vibration, load, rpm, current) FROM STDIN") as cp:
                for r in rows:  # COPY — самый быстрый способ массовой вставки в Timescale
                    cp.write_row((_dt(r["ts"]), r["machine_id"], r["temperature"], r["vibration"], r["load"], r["rpm"], r["current"]))

    def write_prediction(self, p):
        with self.pool.connection() as c:
            c.execute("INSERT INTO predictions(ts, machine_id, probability, model, features) VALUES (%s,%s,%s,%s,%s) "
                      "ON CONFLICT (machine_id, ts) DO NOTHING",
                      (_dt(p["ts"]), p["machine_id"], p["probability"], p["model"], json.dumps(p["features"])))

    def create_alert(self, a):
        aid = uuid.uuid4().hex[:12]
        with self.pool.connection() as c:
            c.execute("INSERT INTO alerts(alert_id, machine_id, ts, severity, probability, reasons) VALUES (%s,%s,%s,%s,%s,%s)",
                      (aid, a["machine_id"], _dt(a["ts"]), a["severity"], a["probability"], json.dumps(a["reasons"], ensure_ascii=False)))
        return {"alert_id": aid, "status": "open", **a}

    def ack_alert(self, alert_id, user):
        with self.pool.connection() as c:
            return c.execute("UPDATE alerts SET status='acknowledged', ack_by=%s, ack_at=now() WHERE alert_id=%s AND status='open'",
                             (user, alert_id)).rowcount == 1

    def alerts(self, status=None, machine_id=None, limit=50):
        with self.pool.connection() as c:
            rows = c.execute("""SELECT alert_id, machine_id, ts, severity, probability, reasons, status, ack_by FROM alerts
                                WHERE (%s::text IS NULL OR status=%s) AND (%s::text IS NULL OR machine_id=%s)
                                ORDER BY ts DESC LIMIT %s""", (status, status, machine_id, machine_id, limit)).fetchall()
        k = ["alert_id", "machine_id", "ts", "severity", "probability", "reasons", "status", "ack_by"]
        return [{**dict(zip(k, r)), "ts": r[2].isoformat()} for r in rows]

    def machine_health(self, machine_id):
        with self.pool.connection() as c:
            r = c.execute("SELECT ts, probability, model, features FROM predictions WHERE machine_id=%s ORDER BY ts DESC LIMIT 1",
                          (machine_id,)).fetchone()
            t = c.execute("""SELECT bucket, avg_temp, avg_vib, max_vib FROM telemetry_hourly WHERE machine_id=%s
                             ORDER BY bucket DESC LIMIT 24""", (machine_id,)).fetchall()
        if not r:
            return None
        return {"machine_id": machine_id, "ts": r[0].isoformat(), "probability": r[1], "model": r[2], "features": r[3],
                "last_24h": [{"hour": b.isoformat(), "avg_temp": float(at), "avg_vib": float(av), "max_vib": float(mv)} for b, at, av, mv in t]}

    def machines(self):
        with self.pool.connection() as c:
            rows = c.execute("""SELECT DISTINCT ON (machine_id) machine_id, ts, probability FROM predictions
                                ORDER BY machine_id, ts DESC""").fetchall()
        return sorted([{"machine_id": m, "ts": t.isoformat(), "probability": p} for m, t, p in rows], key=lambda x: -x["probability"])


_MEM = InMemoryRepo()


def make_repo() -> Repository:
    dsn = os.getenv("DATABASE_URL")
    return TimescaleRepo(dsn) if dsn else _MEM
