from dataclasses import asdict

import pytest

from payguard.chain import BlocklistHandler, TxContext, build_chain
from payguard.datagen import Generator
from payguard.features import UserState, build_features
from payguard.kafka_io import InMemoryBroker, run_consumer_loop
from payguard.resilience import CircuitBreaker
from payguard.service import ScoringService
from payguard.storage import InMemoryFeatureStore, InMemorySink
from payguard.strategies import RulesStrategy, ScoringStrategy, make_strategy


def tx(**kw):
    base = dict(tx_id="t1", user_id="U1", ts="2026-11-01T14:00:00", amount=2500.0, currency="RUB",
                merchant_category="food", payment_method="card", device_id="D1", ip="1.2.3.4", ip_country="RU",
                billing_country="RU")
    return {**base, **kw}


# ---------------------------------------------------------------- features
def test_new_device_and_foreign_ip_detected():
    st = UserState()
    st.update(tx())
    f = build_features(tx(tx_id="t2", device_id="X9", ip_country="NG", ts="2026-11-01T14:05:00"), st)
    assert f["new_device"] == 1 and f["foreign_ip"] == 1 and f["country_mismatch"] == 1
    assert f["sec_since_prev"] == 300


def test_first_transaction_is_not_new_device():
    f = build_features(tx(), UserState())
    assert f["new_device"] == 0 and f["tx_count"] == 0


def test_velocity_window():
    st = UserState()
    for i in range(5):
        st.update(tx(tx_id=f"t{i}", ts=f"2026-11-01T14:0{i}:00"))
    assert build_features(tx(ts="2026-11-01T14:06:00"), st)["tx_last_10m"] == 5


# ---------------------------------------------------------------- chain of responsibility
class Const(ScoringStrategy):
    name = "const"

    def __init__(self, v):
        self.v = v

    def score(self, f):
        return self.v


def test_blocklist_short_circuits_model():
    called = []

    class Spy(Const):
        def score(self, f):
            called.append(1)
            return 0.0

    chain = build_chain(Spy(0), blocklist=BlocklistHandler(devices={"BAD"}))
    ctx = chain.handle(TxContext(tx(device_id="BAD"), build_features(tx(), UserState())))
    assert ctx.decision == "block" and ctx.decided_by == "blocklist" and not called


def test_velocity_rule_blocks_card_testing():
    f = build_features(tx(), UserState())
    f["tx_last_10m"] = 7
    ctx = build_chain(Const(0.0)).handle(TxContext(tx(), f))
    assert ctx.decided_by == "velocity_rule" and ctx.decision == "block"


@pytest.mark.parametrize("score,decision", [(0.1, "approve"), (0.6, "review"), (0.95, "block")])
def test_thresholds(score, decision):
    ctx = build_chain(Const(score)).handle(TxContext(tx(), build_features(tx(), UserState())))
    assert ctx.decision == decision


def test_amount_limit_goes_to_review():
    ctx = build_chain(Const(0.0)).handle(TxContext(tx(amount=500000), build_features(tx(amount=500000), UserState())))
    assert ctx.decision == "review" and ctx.decided_by == "amount_limit"


# ---------------------------------------------------------------- circuit breaker
def test_circuit_breaker_opens_and_recovers():
    now = [0.0]
    cb = CircuitBreaker("m", failure_threshold=2, reset_timeout=10, clock=lambda: now[0])

    def boom():
        raise RuntimeError("model down")

    assert cb.call(boom, fallback=lambda: "fb") == "fb"
    assert cb.call(boom, fallback=lambda: "fb") == "fb"
    assert cb.state == "open"
    assert cb.call(lambda: "real", fallback=lambda: "fb") == "fb"  # открыт — даже не вызываем
    now[0] = 11
    assert cb.call(lambda: "real") == "real" and cb.state == "closed"


def test_model_failure_falls_back_to_rules():
    class Broken(ScoringStrategy):
        name = "broken"

        def score(self, f):
            raise RuntimeError("oom")

    svc = ScoringService(InMemoryFeatureStore(), Broken())
    res = svc.score(tx())
    assert res["model"] == "rules(fallback)" and res["decision"] in ("approve", "review", "block")


# ---------------------------------------------------------------- strategies
def test_xgboost_model_scores_fraud_higher_than_normal():
    s = make_strategy("xgboost")
    if s.name != "xgboost":
        pytest.skip("модель не обучена")
    st = UserState()
    for i in range(20):
        st.update(tx(tx_id=f"h{i}", ts=f"2026-10-{i + 1:02d}T14:00:00"))
    normal = build_features(tx(ts="2026-11-01T14:00:00"), st)
    fraud = build_features(tx(ts="2026-11-01T03:00:00", amount=60000, device_id="X1", ip_country="NG",
                              merchant_category="electronics"), st)
    assert s.score(fraud) > 0.5 > s.score(normal)


def test_rules_strategy_bounded():
    f = {k: 1.0 for k in ["new_device", "foreign_ip", "is_night", "cat_gift_cards", "pay_wallet"]}
    f.update(amount_to_avg=50, tx_last_10m=50)
    assert RulesStrategy().score(f) == 1.0


def test_missing_fields_rejected():
    with pytest.raises(ValueError):
        ScoringService(InMemoryFeatureStore(), RulesStrategy()).score({"tx_id": "x"})


# ---------------------------------------------------------------- integration: Kafka (in-memory) → scorer → sink
def test_pipeline_end_to_end_with_dlq_and_idempotency():
    from services.workers import ScorerHandler, SinkHandler

    broker = InMemoryBroker(partitions=3)
    prod = broker.producer()
    txs = Generator(n_users=50, seed=1).stream(400)
    for t in txs:
        prod.send("transactions.incoming", t.as_event(), key=t.user_id)
    prod.send("transactions.incoming", {"tx_id": "broken"}, key="U0")  # «ядовитое» сообщение
    svc = ScoringService(InMemoryFeatureStore(), make_strategy())
    n = run_consumer_loop(broker.consumer("transactions.incoming", group_id="tx-scorer"), ScorerHandler(svc, prod),
                          producer=prod, dlq_topic="transactions.incoming.dlq", once=True, max_retries=2)
    assert n == 400
    assert len(broker.messages("transactions.incoming.dlq")) == 1
    assert broker.lag("tx-scorer", "transactions.incoming") == 0
    sink = InMemorySink()
    run_consumer_loop(broker.consumer("transactions.scored", group_id="analytics-sink"), SinkHandler(sink), once=True)
    assert len(sink.rows) == 400
    # повторная доставка тех же сообщений (другая группа = перечитывание) не создаёт дублей
    run_consumer_loop(broker.consumer("transactions.scored", group_id="replay"), SinkHandler(sink), once=True)
    assert len(sink.rows) == 400
    alerts = broker.messages("fraud.alerts")
    assert alerts and all(a.json()["decision"] != "approve" for a in alerts)


def test_api_sync_and_async(monkeypatch):
    from fastapi.testclient import TestClient

    import services.api as api

    api.deps.cache_clear()
    c = TestClient(api.app)
    h = {"X-API-Token": "dev-token"}
    assert c.post("/v1/score", json=tx()).status_code == 401
    r = c.post("/v1/score", json=tx(), headers=h)
    assert r.status_code == 200 and r.json()["decision"] in ("approve", "review", "block")
    assert c.get("/v1/transactions/t1", headers=h).json()["tx_id"] == "t1"
    assert c.post("/v1/transactions", json=tx(tx_id="t2"), headers=h).status_code == 202
    assert c.post("/v1/score", json=tx(amount=-1), headers=h).status_code == 422
    assert "approve" in c.get("/v1/stats", headers=h).json() or c.get("/v1/stats", headers=h).json()
