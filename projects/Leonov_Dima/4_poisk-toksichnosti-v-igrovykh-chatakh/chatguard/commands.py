"""Command: действия модерации как объекты с execute()/undo() — их можно журналировать, откладывать и отменять
(апелляция игрока или ошибка модели). ModerationInvoker хранит журнал выполненных команд."""
from __future__ import annotations

import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class PlayerState:
    strikes: int = 0
    muted_until: float = 0.0
    banned: bool = False
    hidden_messages: set = field(default_factory=set)


class PlayerStore:
    """Состояние игроков (в проде — Redis-хэши player:{id}); здесь интерфейс + реализация в памяти."""

    def __init__(self) -> None:
        self.d: dict[str, PlayerState] = {}

    def get(self, pid: str) -> PlayerState:
        return self.d.setdefault(pid, PlayerState())


class RedisPlayerStore(PlayerStore):
    def __init__(self, url: str) -> None:
        import redis

        super().__init__()
        self.r = redis.Redis.from_url(url, decode_responses=True)

    def get(self, pid):
        h = self.r.hgetall(f"player:{pid}")
        st = _RedisState(self.r, pid)
        st.strikes, st.muted_until, st.banned = int(h.get("strikes", 0)), float(h.get("muted_until", 0)), h.get("banned") == "1"
        return st


class _RedisState(PlayerState):
    def __init__(self, r, pid):
        object.__setattr__(self, "_r", r)
        object.__setattr__(self, "_pid", pid)
        super().__init__()

    def __setattr__(self, k, v):
        object.__setattr__(self, k, v)
        if k in ("strikes", "muted_until", "banned") and hasattr(self, "_r"):
            self._r.hset(f"player:{self._pid}", k, int(v) if isinstance(v, bool) else v)
            self._r.expire(f"player:{self._pid}", 30 * 86400)


class ModerationCommand(ABC):
    kind = "base"

    def __init__(self, players: PlayerStore, player_id: str, message_id: str, reason: str) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.players, self.player_id, self.message_id, self.reason = players, player_id, message_id, reason
        self.executed_at: float | None = None

    @abstractmethod
    def execute(self) -> None: ...

    @abstractmethod
    def undo(self) -> None: ...

    def as_dict(self) -> dict:
        return {"action_id": self.id, "action": self.kind, "player_id": self.player_id, "message_id": self.message_id,
                "reason": self.reason, "executed_at": self.executed_at}


class WarnCommand(ModerationCommand):
    kind = "warn"

    def execute(self):
        self.players.get(self.player_id).strikes += 1

    def undo(self):
        st = self.players.get(self.player_id)
        st.strikes = max(0, st.strikes - 1)


class HideMessageCommand(ModerationCommand):
    kind = "hide_message"

    def execute(self):
        self.players.get(self.player_id).hidden_messages.add(self.message_id)
        self.players.get(self.player_id).strikes += 1

    def undo(self):
        st = self.players.get(self.player_id)
        st.hidden_messages.discard(self.message_id)
        st.strikes = max(0, st.strikes - 1)


class MuteCommand(ModerationCommand):
    kind = "mute"

    def __init__(self, *a, minutes: int = 30, **kw) -> None:
        super().__init__(*a, **kw)
        self.minutes, self._prev = minutes, 0.0

    def execute(self):
        st = self.players.get(self.player_id)
        self._prev = st.muted_until
        st.muted_until = max(st.muted_until, time.time() + self.minutes * 60)
        st.strikes += 1

    def undo(self):
        st = self.players.get(self.player_id)
        st.muted_until, st.strikes = self._prev, max(0, st.strikes - 1)

    def as_dict(self):
        return {**super().as_dict(), "minutes": self.minutes}


class EscalateCommand(ModerationCommand):
    """Угрозы реальным насилием не решаются автоматически: блокировка чата + кейс модератору."""
    kind = "escalate"

    def execute(self):
        st = self.players.get(self.player_id)
        self._prev = st.muted_until
        st.muted_until = time.time() + 24 * 3600
        st.hidden_messages.add(self.message_id)

    def undo(self):
        st = self.players.get(self.player_id)
        st.muted_until = self._prev
        st.hidden_messages.discard(self.message_id)


class ModerationInvoker:
    def __init__(self) -> None:
        self.log: dict[str, ModerationCommand] = {}

    def run(self, cmd: ModerationCommand) -> ModerationCommand:
        cmd.execute()
        cmd.executed_at = time.time()
        self.log[cmd.id] = cmd
        return cmd

    def undo(self, action_id: str) -> ModerationCommand:
        cmd = self.log.pop(action_id)
        cmd.undo()
        return cmd


KINDS = {c.kind: c for c in (WarnCommand, HideMessageCommand, MuteCommand, EscalateCommand)}


def rebuild(players: PlayerStore, action: dict) -> ModerationCommand:
    """Восстанавливает команду из журнала (PostgreSQL), чтобы отменить её в другом процессе (апелляция через API)."""
    cmd = KINDS[action["action"]](players, action["player_id"], action["message_id"], action.get("reason", ""))
    cmd.id = action["action_id"]
    return cmd
