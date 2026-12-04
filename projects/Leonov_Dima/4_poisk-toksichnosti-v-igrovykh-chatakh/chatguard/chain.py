"""Chain of Responsibility: обработка сообщения чата.

MuteCheckHandler → FloodHandler → LinkBlocklistHandler → ClassifierHandler → PolicyHandler
Ранние звенья дешёвые (Redis/regex) и отсекают очевидное до вызова модели.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

from .classifiers import ToxicityStrategy
from .commands import (EscalateCommand, HideMessageCommand, ModerationCommand, MuteCommand, PlayerStore, WarnCommand)
from .normalize import normalize, urls


@dataclass
class MsgContext:
    msg: dict
    scores: dict[str, float] = field(default_factory=dict)
    verdict: str = "clean"            # clean | toxic | spam | threat | muted
    decided_by: str | None = None
    commands: list[ModerationCommand] = field(default_factory=list)
    deliver: bool = True


class Handler:
    def __init__(self) -> None:
        self._next: Handler | None = None

    def then(self, nxt: "Handler") -> "Handler":
        self._next = nxt
        return nxt

    def handle(self, ctx: MsgContext) -> MsgContext:
        if self.process(ctx) or not self._next:
            return ctx
        return self._next.handle(ctx)

    def process(self, ctx: MsgContext) -> bool:
        return False


class MuteCheckHandler(Handler):
    def __init__(self, players: PlayerStore) -> None:
        super().__init__()
        self.players = players

    def process(self, ctx):
        if self.players.get(ctx.msg["player_id"]).muted_until > time.time():
            ctx.verdict, ctx.decided_by, ctx.deliver = "muted", "mute_check", False
            return True
        return False


class FloodHandler(Handler):
    """Флуд: > max_msgs сообщений за window секунд или одинаковый текст 3 раза подряд (в проде — счётчики в Redis)."""

    def __init__(self, max_msgs: int = 6, window: float = 10.0) -> None:
        super().__init__()
        self.max_msgs, self.window = max_msgs, window
        self.times: dict[str, deque] = defaultdict(lambda: deque(maxlen=50))
        self.last: dict[str, deque] = defaultdict(lambda: deque(maxlen=3))

    def process(self, ctx):
        pid, now = ctx.msg["player_id"], ctx.msg.get("ts_epoch", time.time())
        q = self.times[pid]
        q.append(now)
        while q and now - q[0] > self.window:
            q.popleft()
        last = self.last[pid]
        last.append(normalize(ctx.msg["text"]))
        if len(q) > self.max_msgs or (len(last) == 3 and len(set(last)) == 1):
            ctx.verdict, ctx.decided_by, ctx.deliver = "spam", "flood", False
            ctx.scores = {"spam": 1.0}
            return True
        return False


class LinkBlocklistHandler(Handler):
    def __init__(self, domains: set[str] | None = None) -> None:
        super().__init__()
        self.domains = domains or {"skins-free.ru", "csgo-drop.win", "gold-shop.biz", "boost-pro.net"}

    def process(self, ctx):
        bad = [u for u in urls(ctx.msg["text"]) if any(d in u for d in self.domains)]
        if bad:
            ctx.verdict, ctx.decided_by, ctx.deliver, ctx.scores = "spam", "link_blocklist", False, {"spam": 1.0}
            return True
        return False


class ClassifierHandler(Handler):
    def __init__(self, model: ToxicityStrategy) -> None:
        super().__init__()
        self.model = model

    def process(self, ctx):
        if not ctx.scores:
            ctx.scores = self.model.predict([ctx.msg["text"]])[0]
        return False


class PolicyHandler(Handler):
    """Политика: порог по каждой метке + эскалация по числу предупреждений игрока (strikes)."""

    def __init__(self, players: PlayerStore, thresholds: dict[str, float] | None = None) -> None:
        super().__init__()
        self.players = players
        self.th = thresholds or {"threat": 0.5, "insult": 0.6, "spam": 0.6}

    def process(self, ctx):
        s, pid, mid = ctx.scores, ctx.msg["player_id"], ctx.msg["message_id"]
        st = self.players.get(pid)
        if s.get("threat", 0) >= self.th["threat"]:
            ctx.verdict, ctx.deliver = "threat", False
            ctx.commands.append(EscalateCommand(self.players, pid, mid, "угроза"))
        elif s.get("insult", 0) >= self.th["insult"]:
            ctx.verdict, ctx.deliver = "toxic", False
            if st.strikes >= 2:
                ctx.commands.append(MuteCommand(self.players, pid, mid, "оскорбления, повторно", minutes=30 * st.strikes))
            else:
                ctx.commands.append(HideMessageCommand(self.players, pid, mid, "оскорбление"))
        elif s.get("spam", 0) >= self.th["spam"]:
            ctx.verdict, ctx.deliver = "spam", False
            ctx.commands.append(WarnCommand(self.players, pid, mid, "спам"))
        ctx.decided_by = ctx.decided_by or ("policy" if ctx.commands else None)
        return True


def build_chain(players: PlayerStore, model: ToxicityStrategy) -> Handler:
    head = MuteCheckHandler(players)
    head.then(FloodHandler()).then(LinkBlocklistHandler()).then(ClassifierHandler(model)).then(PolicyHandler(players))
    return head
