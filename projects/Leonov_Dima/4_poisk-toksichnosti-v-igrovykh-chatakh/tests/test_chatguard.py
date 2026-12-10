import time

import pytest

from chatguard.chain import FloodHandler, MsgContext, build_chain
from chatguard.classifiers import TfidfStrategy, ToxicityStrategy, make_strategy
from chatguard.commands import HideMessageCommand, ModerationInvoker, MuteCommand, PlayerStore, rebuild
from chatguard.kafka_io import InMemoryBroker, run_consumer_loop
from chatguard.normalize import normalize
from chatguard.service import ModerationService
from chatguard.storage import InMemoryIndex, InMemoryRepo


class Fixed(ToxicityStrategy):
    name = "fixed"

    def __init__(self, **s):
        self.s = {"insult": 0.0, "threat": 0.0, "spam": 0.0, **s}

    def predict(self, texts):
        return [dict(self.s) for _ in texts]


def m(text, pid="P1", mid=None, **kw):
    return {"message_id": mid or f"m{time.time_ns()}", "player_id": pid, "channel_id": "c1", "text": text, **kw}


@pytest.mark.parametrize("raw,norm", [("н00б", "нооб"), ("у-р-о-д", "урод"), ("нууууб", "нуб"), ("тy нyб", "ту нуб"),
                                      ("заходи на skins-free.ru", "заходи на url")])
def test_normalize_deobfuscates(raw, norm):
    assert normalize(raw) == norm


def test_flood_detected():
    f = FloodHandler(max_msgs=3, window=10)
    res = [f.process(MsgContext(m(f"msg {i}", ts_epoch=100 + i * 0.5))) for i in range(5)]
    assert res[:3] == [False, False, False] and res[3]


def test_repeated_text_is_spam():
    f = FloodHandler()
    out = [f.process(MsgContext(m("КУПИ ГОЛДУ", ts_epoch=100 + i * 5))) for i in range(3)]
    assert out == [False, False, True]


def test_blocked_domain_skips_model():
    called = []

    class Spy(Fixed):
        def predict(self, t):
            called.append(1)
            return super().predict(t)

    ctx = build_chain(PlayerStore(), Spy()).handle(MsgContext(m("бесплатно тут: csgo-drop.win")))
    assert ctx.verdict == "spam" and ctx.decided_by == "link_blocklist" and not called


def test_policy_escalates_repeated_insults_to_mute():
    players = PlayerStore()
    svc = ModerationService(players, Fixed(insult=0.9))
    kinds = [svc.moderate(m(f"text{i}", mid=f"x{i}", ts_epoch=1000 + i * 60))["actions"][0]["action"] for i in range(3)]
    assert kinds[:2] == ["hide_message", "hide_message"] and kinds[2] == "mute"
    assert svc.moderate(m("ещё", mid="x9"))["verdict"] == "muted"


def test_threat_is_escalated_not_auto_resolved():
    r = ModerationService(PlayerStore(), Fixed(threat=0.95)).moderate(m("..."))
    assert r["verdict"] == "threat" and r["actions"][0]["action"] == "escalate" and not r["deliver"]


def test_command_undo_restores_state():
    players, inv = PlayerStore(), ModerationInvoker()
    c = inv.run(MuteCommand(players, "P1", "m1", "x", minutes=10))
    inv.run(HideMessageCommand(players, "P1", "m2", "y"))
    assert players.get("P1").strikes == 2 and players.get("P1").muted_until > time.time()
    inv.undo(c.id)
    assert players.get("P1").strikes == 1 and players.get("P1").muted_until == 0
    # отмена из журнала БД в другом процессе
    cmd = rebuild(players, {"action_id": "a", "action": "hide_message", "player_id": "P1", "message_id": "m2"})
    cmd.undo()
    assert players.get("P1").strikes == 0 and "m2" not in players.get("P1").hidden_messages


def test_trained_model_on_examples():
    s = make_strategy()
    p = s.predict(["ты нуб, удали игру", "найду тебя в реале и побью", "го на мид", "убей босса первым",
                   "лучший сайт скинов gold-shop.biz промокод 123"])
    assert p[0]["insult"] > .5 and p[1]["threat"] > .5 and p[4]["spam"] > .5
    assert max(p[2].values()) < .5 and max(p[3].values()) < .5


def test_kafka_flow_with_observers_and_dlq():
    from services.worker import Handler, build

    broker = InMemoryBroker(3)
    prod = broker.producer()
    for t in ["gg wp", "ты нуб, удали игру", "найду тебя в реале и побью", "го на мид"]:
        prod.send("chat.messages", m(t, pid="P7"), key="c1")
    prod.send("chat.messages", {"text": "нет id"}, key="c1")
    repo, idx = InMemoryRepo(), InMemoryIndex()
    n = run_consumer_loop(broker.consumer("chat.messages", group_id="moderation"), Handler(build(prod, repo, idx, PlayerStore())),
                          producer=prod, dlq_topic="chat.messages.dlq", once=True, max_retries=1)
    assert n == 4 and len(broker.messages("chat.messages.dlq")) == 1
    # после угрозы игрок в муте на 24 ч: его следующее «го на мид» не доставляется
    assert len(broker.messages("chat.delivered")) == 1 and len(broker.messages("moderation.events")) == 3
    assert {a["action"] for a in repo.rows.values()} == {"hide_message", "escalate"}
    assert idx.search(verdict="threat")


def test_api_moderate_and_revert(monkeypatch):
    from fastapi.testclient import TestClient

    import services.api as api

    api.deps.cache_clear()
    c = TestClient(api.app)
    h = {"X-API-Token": "dev-token"}
    r = c.post("/v1/moderate", json={"player_id": "P9", "text": "ты нуб, удали игру"}, headers=h).json()
    assert r["verdict"] == "toxic" and r["actions"]
    aid = r["actions"][0]["action_id"]
    assert c.get("/v1/players/P9", headers=h).json()["strikes"] == 1
    assert c.post(f"/v1/actions/{aid}/revert", headers=h).json()["status"] == "reverted"
    assert c.get("/v1/players/P9", headers=h).json()["strikes"] == 0
    assert c.post(f"/v1/actions/{aid}/revert", headers=h).status_code == 409
    assert c.post("/v1/messages", json={"player_id": "P9", "text": "gg"}, headers=h).status_code == 202
    assert c.post("/v1/moderate", json={"player_id": "P9", "text": ""}, headers=h).status_code == 422
