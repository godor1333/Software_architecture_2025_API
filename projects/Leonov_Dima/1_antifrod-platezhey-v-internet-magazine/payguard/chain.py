"""Chain of Responsibility: конвейер принятия решения по транзакции.

BlocklistHandler → VelocityHandler → AmountLimitHandler → ModelHandler → DecisionHandler.
Любое звено может принять окончательное решение (block / review) и прервать цепочку.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .resilience import CircuitBreaker
from .strategies import RulesStrategy, ScoringStrategy


@dataclass
class TxContext:
    tx: dict
    features: dict[str, float]
    score: float | None = None
    decision: str | None = None
    decided_by: str | None = None
    reasons: list[str] = field(default_factory=list)
    model: str | None = None


class Handler:
    def __init__(self) -> None:
        self._next: Handler | None = None

    def then(self, nxt: "Handler") -> "Handler":
        self._next = nxt
        return nxt

    def handle(self, ctx: TxContext) -> TxContext:
        if self.process(ctx) or self._next is None:
            return ctx
        return self._next.handle(ctx)

    def process(self, ctx: TxContext) -> bool:  # True = решение принято, дальше не идём
        return False


class BlocklistHandler(Handler):
    def __init__(self, devices: set[str] | None = None, ips: set[str] | None = None) -> None:
        super().__init__()
        self.devices, self.ips = devices or set(), ips or set()

    def process(self, ctx):
        if ctx.tx["device_id"] in self.devices or ctx.tx["ip"] in self.ips:
            ctx.decision, ctx.decided_by, ctx.score = "block", "blocklist", 1.0
            ctx.reasons.append("устройство или IP в чёрном списке")
            return True
        return False


class VelocityHandler(Handler):
    """Card testing: много платежей за 10 минут."""

    def __init__(self, max_10m: int = 6) -> None:
        super().__init__()
        self.max_10m = max_10m

    def process(self, ctx):
        if ctx.features["tx_last_10m"] >= self.max_10m:
            ctx.decision, ctx.decided_by, ctx.score = "block", "velocity_rule", 0.99
            ctx.reasons.append(f"{int(ctx.features['tx_last_10m'])} платежей за 10 минут")
            return True
        return False


class AmountLimitHandler(Handler):
    def __init__(self, hard_limit: float = 300_000) -> None:
        super().__init__()
        self.hard_limit = hard_limit

    def process(self, ctx):
        if ctx.tx["amount"] >= self.hard_limit:
            ctx.decision, ctx.decided_by = "review", "amount_limit"
            ctx.reasons.append(f"сумма ≥ {self.hard_limit:,.0f}")
            return True
        return False


class ModelHandler(Handler):
    """Скоринг моделью через Circuit Breaker; при сбоях модели — fallback на правила."""

    def __init__(self, strategy: ScoringStrategy, breaker: CircuitBreaker | None = None) -> None:
        super().__init__()
        self.strategy, self.fallback = strategy, RulesStrategy()
        self.breaker = breaker or CircuitBreaker("model", failure_threshold=5, reset_timeout=30)

    def process(self, ctx):
        used = {"name": self.strategy.name}

        def fb(f):
            used["name"] = "rules(fallback)"
            return self.fallback.score(f)

        ctx.score = self.breaker.call(self.strategy.score, ctx.features, fallback=fb)
        ctx.model = used["name"]
        for k, why in [("new_device", "новое устройство"), ("foreign_ip", "IP из новой страны"), ("is_night", "ночное время")]:
            if ctx.features.get(k):
                ctx.reasons.append(why)
        if ctx.features.get("amount_to_avg", 0) > 3:
            ctx.reasons.append(f"сумма в {ctx.features['amount_to_avg']:.1f} раза выше средней")
        return False


class DecisionHandler(Handler):
    def __init__(self, block: float = 0.85, review: float = 0.5) -> None:
        super().__init__()
        self.block, self.review = block, review

    def process(self, ctx):
        s = ctx.score or 0.0
        ctx.decision = "block" if s >= self.block else "review" if s >= self.review else "approve"
        ctx.decided_by = ctx.decided_by or "model"
        return True


def build_chain(strategy: ScoringStrategy, blocklist: BlocklistHandler | None = None, block: float = 0.85,
                review: float = 0.5) -> Handler:
    head = blocklist or BlocklistHandler()
    head.then(VelocityHandler()).then(AmountLimitHandler()).then(ModelHandler(strategy)).then(DecisionHandler(block, review))
    return head
