"""ModerationService: цепочка обработки сообщения → команды модерации → событие для подписчиков (Observer).

Подписчики: журнал в PostgreSQL, индекс сообщений в Elasticsearch, публикация в Kafka moderation.events.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from .chain import MsgContext, build_chain
from .classifiers import ToxicityStrategy
from .commands import ModerationInvoker, PlayerStore, rebuild


class ModerationService:
    def __init__(self, players: PlayerStore, model: ToxicityStrategy) -> None:
        self.players, self.model = players, model
        self.chain = build_chain(players, model)
        self.invoker = ModerationInvoker()
        self.subscribers: list = []

    def subscribe(self, fn) -> "ModerationService":
        self.subscribers.append(fn)
        return self

    def moderate(self, msg: dict) -> dict:
        for k in ("message_id", "player_id", "text"):
            if not msg.get(k):
                raise ValueError(f"missing {k}")
        t0 = time.perf_counter()
        msg = {**msg, "ts": msg.get("ts") or datetime.now(timezone.utc).isoformat()}
        ctx = self.chain.handle(MsgContext(msg))
        actions = [self.invoker.run(c).as_dict() for c in ctx.commands]
        res = {"message_id": msg["message_id"], "player_id": msg["player_id"], "channel_id": msg.get("channel_id"),
               "verdict": ctx.verdict, "deliver": ctx.deliver, "decided_by": ctx.decided_by,
               "scores": {k: round(v, 4) for k, v in ctx.scores.items()}, "actions": actions, "model": self.model.name,
               "latency_ms": round((time.perf_counter() - t0) * 1000, 2)}
        for fn in self.subscribers:
            fn(msg, res)
        return res

    def undo(self, action_id: str, journal: dict | None = None) -> dict:
        """Отмена действия (апелляция). Команда берётся из журнала процесса или восстанавливается из БД."""
        if action_id in self.invoker.log:
            return self.invoker.undo(action_id).as_dict()
        if journal is None:
            raise KeyError(action_id)
        cmd = rebuild(self.players, journal)
        cmd.undo()
        return cmd.as_dict()
