import numpy as np
import pytest

from machinewatch.alerting import AlertService, WebhookNotifier, explain
from machinewatch.datagen import MachineSpec, label, simulate
from machinewatch.features import FEATURES, WindowState
from machinewatch.kafka_io import InMemoryBroker, run_consumer_loop
from machinewatch.models import FailureModel, ThresholdRule, make_model
from machinewatch.resilience import CircuitBreaker
from machinewatch.service import PredictorService
from machinewatch.storage import InMemoryRepo

SPEC = MachineSpec("M900", "pump", 60, 3.0, 2900)


@pytest.fixture(scope="module")
def sim():
    return simulate(SPEC, 20 * 1440, seed=8)


def test_simulation_has_failures_and_labels(sim):
    recs, fails = sim
    y = label(recs, fails)
    assert fails and 0 < y.mean() < 0.5 and set(recs[0]) >= {"temperature", "vibration", "load", "rpm", "current"}


def test_vibration_grows_before_failure(sim):
    recs, fails = sim
    f = fails[0]
    before = np.mean([r["vibration"] for r in recs[f - 180:f - 60]])
    normal = np.mean([r["vibration"] for r in recs[max(0, f - 6000):f - 4000]])
    assert before > normal


def test_window_features_complete_and_baseline_ignores_spikes():
    st = WindowState()
    for k in range(400):
        st.add({"temperature": 50, "vibration": 2.0 if k != 200 else 20.0, "load": 60, "rpm": 1000, "current": 35})
    f = st.features()
    assert set(f) == set(FEATURES) and abs(f["vib_vs_baseline"] - 1) < 0.05 and abs(f["vib_slope_6h"]) < 0.1


def test_load_normalized_feature():
    a, b = WindowState(), WindowState()
    for _ in range(100):
        a.add({"temperature": 50, "vibration": 2, "load": 40, "rpm": 1000, "current": 30})
        b.add({"temperature": 50, "vibration": 4, "load": 80, "rpm": 1000, "current": 40})
    assert abs(a.features()["vib_per_load_1h"] - b.features()["vib_per_load_1h"]) < 1e-6


def test_trained_model_ranks_degraded_higher(sim):
    m = make_model()
    if m.name != "xgboost":
        pytest.skip("модель не обучена")
    recs, fails = sim
    svc = PredictorService(m, every_n=10)
    preds = [p for r in recs if (p := svc.add(r))]
    f_ts = recs[0]["ts"] + fails[0] * 60
    near = [p["probability"] for p in preds if f_ts - 3 * 3600 < p["ts"] <= f_ts]
    far = [p["probability"] for p in preds if p["ts"] < f_ts - 72 * 3600]
    assert near and far and np.mean(near) > np.mean(far) + 0.3


def test_alert_hysteresis_and_cooldown():
    got = []
    a = AlertService(threshold=0.5, cooldown_s=3600).subscribe(got.append)
    f = {k: 0.0 for k in FEATURES} | {"vib_vs_baseline": 2.0}
    seq = [(0, .7), (600, .8), (1200, .3), (1800, .9), (7200, .9)]
    res = [a.on_prediction({"machine_id": "M1", "ts": t, "probability": p, "features": f}) for t, p in seq]
    assert res[0] and not res[1] and not res[2] and not res[3] and res[4]   # cooldown 1 ч, затем снова тревога
    assert "вибрация выше нормы станка в 2.0 раза" in got[0]["reasons"]


def test_webhook_failures_open_breaker_without_losing_alerts():
    saved = []
    hook = WebhookNotifier("http://127.0.0.1:9/never", CircuitBreaker("w", failure_threshold=2, reset_timeout=600), timeout=0.2)
    a = AlertService(threshold=0.5, cooldown_s=0).subscribe(saved.append).subscribe(hook)
    for i in range(4):
        a.state.clear()
        a.on_prediction({"machine_id": f"M{i}", "ts": i, "probability": .9, "features": {}})
    assert len(saved) == 4 and hook.breaker.state == "open" and hook.skipped == 4


def test_kafka_pipeline_writer_predictor_alerter(sim):
    from services.workers import AlerterHandler, PredictorHandler, WriterHandler

    class Hot(FailureModel):
        name = "hot"

        def predict(self, rows):
            return [0.95 if r["vib_vs_baseline"] > 1.4 else 0.05 for r in rows]

    recs, _ = sim
    broker = InMemoryBroker(3)
    prod = broker.producer()
    for r in recs[:6000]:
        prod.send("telemetry.raw", r, key=r["machine_id"])
    prod.send("telemetry.raw", {"machine_id": "M900"}, key="M900")  # битое показание → DLQ
    repo = InMemoryRepo()
    run_consumer_loop(broker.consumer("telemetry.raw", group_id="telemetry-writer"), WriterHandler(repo), once=True)
    n = run_consumer_loop(broker.consumer("telemetry.raw", group_id="failure-predictor"), PredictorHandler(PredictorService(Hot()), prod),
                          producer=prod, dlq_topic="telemetry.raw.dlq", once=True, max_retries=1)
    assert n == 6000 and len(broker.messages("telemetry.raw.dlq")) == 1
    alerts = AlertService(0.5).subscribe(lambda a: prod.send("alerts", repo.create_alert(a), key=a["machine_id"]))
    run_consumer_loop(broker.consumer("predictions", group_id="alerter"), AlerterHandler(repo, alerts), once=True)
    assert len(broker.messages("predictions")) == len([1 for k in range(6000) if k + 1 >= 60 and (k + 1) % 10 == 0])
    assert repo.machine_health("M900")["probability"] in (0.05, 0.95)


def test_threshold_rule_monotonic():
    r = ThresholdRule()
    lo, hi = r.predict([{"vib_vs_baseline": 1.0}, {"vib_vs_baseline": 3.0}])
    assert lo == 0 and hi == 1


def test_api(sim):
    from fastapi.testclient import TestClient

    import services.api as api

    api.deps.cache_clear()
    c = TestClient(api.app)
    h = {"X-API-Token": "dev-token"}
    recs, _ = sim
    win = recs[:120]
    r = c.post("/v1/predict", json={"readings": win}, headers=h)
    assert r.status_code == 200 and 0 <= r.json()["probability"] <= 1
    assert c.post("/v1/predict", json={"readings": win[:10]}, headers=h).status_code == 422
    assert c.post("/v1/telemetry", json={"readings": win}, headers=h).json()["accepted"] == 120
    bad = dict(win[0], vibration=-1)
    assert c.post("/v1/telemetry", json={"readings": [bad]}, headers=h).status_code == 422
    repo = api.deps()["repo"]
    a = repo.create_alert({"machine_id": "M1", "ts": 1.0, "probability": .9, "severity": "critical", "reasons": []})
    assert c.post(f"/v1/alerts/{a['alert_id']}/ack", headers=h).status_code == 200
    assert c.post(f"/v1/alerts/{a['alert_id']}/ack", headers=h).status_code == 409
    assert c.get("/v1/machines/NOPE/health", headers=h).status_code == 404
