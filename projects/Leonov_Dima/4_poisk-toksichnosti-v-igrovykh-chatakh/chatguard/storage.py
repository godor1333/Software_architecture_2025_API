"""Repository (PostgreSQL: журнал модерации) и поиск по сообщениям (Elasticsearch) + реализации в памяти."""
from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod


class ModerationRepository(ABC):
    @abstractmethod
    def save_action(self, action: dict, message: dict, scores: dict) -> None: ...

    @abstractmethod
    def revert(self, action_id: str, by: str) -> None: ...

    @abstractmethod
    def actions(self, player_id: str | None = None, status: str | None = None, limit: int = 50) -> list[dict]: ...

    @abstractmethod
    def stats(self) -> dict: ...

    def get(self, action_id: str) -> dict | None:
        return next((a for a in self.actions(limit=100000) if a["action_id"] == action_id), None)


class MessageIndex(ABC):
    @abstractmethod
    def index(self, msg: dict, verdict: str, scores: dict) -> None: ...

    @abstractmethod
    def search(self, q: str = "", player_id: str | None = None, verdict: str | None = None, limit: int = 20) -> list[dict]: ...


class InMemoryRepo(ModerationRepository):
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    def save_action(self, action, message, scores):
        self.rows[action["action_id"]] = {**action, "text": message["text"], "channel_id": message.get("channel_id"),
                                          "scores": scores, "status": "open" if action["action"] == "escalate" else "applied"}

    def revert(self, action_id, by):
        self.rows[action_id]["status"] = "reverted"
        self.rows[action_id]["reverted_by"] = by

    def actions(self, player_id=None, status=None, limit=50):
        r = [a for a in self.rows.values() if (not player_id or a["player_id"] == player_id) and (not status or a["status"] == status)]
        return r[-limit:]

    def stats(self):
        out: dict[str, int] = {}
        for a in self.rows.values():
            out[a["action"]] = out.get(a["action"], 0) + 1
        return out


class PgRepo(ModerationRepository):
    def __init__(self, dsn: str) -> None:
        from psycopg_pool import ConnectionPool

        self.pool = ConnectionPool(dsn, min_size=1, max_size=int(os.getenv("DB_POOL_SIZE", 5)), kwargs={"autocommit": True},
                                   open=True, timeout=30)

    def save_action(self, a, m, scores):
        with self.pool.connection() as c:
            c.execute("""INSERT INTO moderation_actions(action_id, message_id, player_id, channel_id, action, reason, minutes,
                                                          text, scores, status)
                         VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (message_id, action) DO NOTHING""",
                      (a["action_id"], a["message_id"], a["player_id"], m.get("channel_id"), a["action"], a["reason"],
                       a.get("minutes"), m["text"], json.dumps(scores), "open" if a["action"] == "escalate" else "applied"))

    def revert(self, action_id, by):
        with self.pool.connection() as c:
            c.execute("UPDATE moderation_actions SET status='reverted', reverted_by=%s, reverted_at=now() WHERE action_id=%s",
                      (by, action_id))

    def actions(self, player_id=None, status=None, limit=50):
        with self.pool.connection() as c:
            rows = c.execute("""SELECT action_id, message_id, player_id, channel_id, action, reason, minutes, text, scores, status,
                                       created_at FROM moderation_actions
                                WHERE (%s::text IS NULL OR player_id=%s) AND (%s::text IS NULL OR status=%s)
                                ORDER BY created_at DESC LIMIT %s""", (player_id, player_id, status, status, limit)).fetchall()
        keys = ["action_id", "message_id", "player_id", "channel_id", "action", "reason", "minutes", "text", "scores", "status", "created_at"]
        return [{**dict(zip(keys, r)), "created_at": r[-1].isoformat()} for r in rows]

    def stats(self):
        with self.pool.connection() as c:
            return dict(c.execute("SELECT action, count(*) FROM moderation_actions GROUP BY action").fetchall())

    def get(self, action_id):
        with self.pool.connection() as c:
            r = c.execute("SELECT action_id, message_id, player_id, action, reason, status FROM moderation_actions "
                          "WHERE action_id=%s", (action_id,)).fetchone()
        return dict(zip(["action_id", "message_id", "player_id", "action", "reason", "status"], r)) if r else None


class InMemoryIndex(MessageIndex):
    def __init__(self) -> None:
        self.docs: list[dict] = []

    def index(self, msg, verdict, scores):
        self.docs.append({**msg, "verdict": verdict, **{f"score_{k}": v for k, v in scores.items()}})

    def search(self, q="", player_id=None, verdict=None, limit=20):
        r = [d for d in self.docs if q.lower() in d["text"].lower() and (not player_id or d["player_id"] == player_id)
             and (not verdict or d["verdict"] == verdict)]
        return r[-limit:]


class ElasticIndex(MessageIndex):
    INDEX = "chat-messages"

    def __init__(self, url: str) -> None:
        import time

        from elasticsearch import Elasticsearch

        self.es = Elasticsearch(url, request_timeout=30)
        for attempt in range(60):
            try:
                if not self.es.indices.exists(index=self.INDEX):
                    self.es.indices.create(index=self.INDEX, mappings={"properties": {
                        "text": {"type": "text", "analyzer": "russian"}, "player_id": {"type": "keyword"},
                        "channel_id": {"type": "keyword"}, "verdict": {"type": "keyword"}, "ts": {"type": "date"}}})
                break
            except Exception:
                if attempt == 59:
                    raise
                time.sleep(2)

    def index(self, msg, verdict, scores):
        self.es.index(index=self.INDEX, id=msg["message_id"], document={
            "text": msg["text"], "player_id": msg["player_id"], "channel_id": msg.get("channel_id"), "ts": msg.get("ts"),
            "verdict": verdict, **{f"score_{k}": v for k, v in scores.items()}})

    def search(self, q="", player_id=None, verdict=None, limit=20):
        flt = [{"term": {"player_id": player_id}}] if player_id else []
        flt += [{"term": {"verdict": verdict}}] if verdict else []
        must = [{"match": {"text": q}}] if q else [{"match_all": {}}]
        r = self.es.search(index=self.INDEX, size=limit, query={"bool": {"must": must, "filter": flt}})
        return [{"message_id": h["_id"], **h["_source"]} for h in r["hits"]["hits"]]


_REPO, _INDEX = InMemoryRepo(), InMemoryIndex()


def make_repo() -> ModerationRepository:
    dsn = os.getenv("DATABASE_URL")
    return PgRepo(dsn) if dsn else _REPO


def make_index() -> MessageIndex:
    url = os.getenv("ELASTIC_URL")
    return ElasticIndex(url) if url else _INDEX
