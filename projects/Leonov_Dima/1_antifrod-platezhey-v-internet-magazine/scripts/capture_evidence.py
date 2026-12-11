"""Capture real HTTP responses from a fresh local PayGuard service.

Terminal 1: python -m uvicorn services.api:app --host 127.0.0.1 --port 18201
Terminal 2: python scripts/capture_evidence.py
Redis, ClickHouse and Kafka env vars must be unset for this in-memory demo.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-url", default="http://127.0.0.1:18201")
    args = ap.parse_args()
    out = ROOT / "docs" / "evidence"
    out.mkdir(parents=True, exist_ok=True)
    records = []

    def call(method, path, body=None, token=True):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-API-Token"] = "dev-token"
        req = Request(args.base_url + path,
                      data=json.dumps(body).encode() if body is not None else None,
                      headers=headers, method=method)
        try:
            response = urlopen(req, timeout=30)
        except HTTPError as error:
            response = error
        result = json.loads(response.read())
        records.append(dict(method=method, path=path, request=body,
                            status=response.status, response=result))
        return response.status, result

    def save(name, value):
        (out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    status, health = call("GET", "/health")
    assert status == 200 and health["model"] == "xgboost", health
    base = dict(tx_id="evidence-normal", user_id="evidence-user", ts="2026-11-01T14:00:00",
                amount=2500.0, currency="RUB", merchant_category="food", payment_method="card",
                device_id="D1", ip="192.0.2.10", ip_country="RU", billing_country="RU")
    history = [{**base, "tx_id": f"evidence-history-{i}", "ts": f"2026-10-{i + 1:02d}T14:00:00"}
               for i in range(20)]
    for tx in history:
        assert call("POST", "/v1/score", tx)[0] == 200
    normal = dict(base)
    suspicious = {**base, "tx_id": "evidence-suspicious", "ts": "2026-11-02T03:00:00",
                  "amount": 60000.0, "device_id": "X1", "ip_country": "NG",
                  "merchant_category": "electronics"}
    s1, r1 = call("POST", "/v1/score", normal)
    s2, r2 = call("POST", "/v1/score", suspicious)
    assert s1 == s2 == 200
    assert r1["model"] == r2["model"] == "xgboost", (r1, r2)
    assert r2["score"] > r1["score"]
    sg, readback = call("GET", "/v1/transactions/evidence-suspicious")
    assert sg == 200 and readback == r2
    ss, stats = call("GET", "/v1/stats")
    assert ss == 200 and sum(v["count"] for v in stats.values()) == 22, "Restart API for a clean run"
    assert call("POST", "/v1/score", normal, token=False)[0] == 401
    assert call("POST", "/v1/score", {**normal, "amount": -1})[0] == 422
    save("normal_request.json", normal)
    save("normal_response.json", r1)
    save("suspicious_request.json", suspicious)
    save("suspicious_response.json", r2)
    save("history_requests.json", history)
    save("readback.json", readback)
    save("health.json", health)
    save("stats.json", stats)
    save("http_trace.json", records)
    model = ROOT / "models" / "xgb_fraud.json"
    save("run_manifest.json", {
        "captured_at": datetime.now(timezone.utc).isoformat(), "base_url": args.base_url,
        "mode": "HTTP FastAPI; XGBoost saved model; in-memory feature store, decision sink and broker",
        "not_exercised": ["Docker Compose", "Redis", "ClickHouse", "external Kafka", "Grafana"],
        "python": platform.python_version(),
        "packages": {p: importlib.metadata.version(p) for p in ["fastapi", "uvicorn", "xgboost", "numpy", "scikit-learn"]},
        "model": str(model.relative_to(ROOT)), "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
        "normal": r1, "suspicious": r2, "scored_transactions": 22,
        "validation": {"unauthorized": 401, "negative_amount": 422, "readback_matches_score": True},
        "data": "Synthetic deterministic control examples; not a new quality evaluation"
    })
    print(json.dumps({"normal": r1, "suspicious": r2, "stats": stats}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
