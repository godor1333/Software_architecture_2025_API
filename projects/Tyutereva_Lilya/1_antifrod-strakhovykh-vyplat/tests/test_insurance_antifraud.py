from fastapi.testclient import TestClient
from api.main import app, evaluate_claim_pipeline
from models import ClaimDecision, InsuranceClaimEvent

client = TestClient(app)


def test_health_endpoint():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["strategy"] in {"hybrid", "ml_only", "rules_only"}


def test_policy_limit_exceeded_rejected():
    ev = InsuranceClaimEvent(
        claim_id="test-over-limit-1",
        policy_id="POL-OVR-1",
        client_id="CLT-OVR-1",
        object_id="VIN-OVR-1",
        phone="+7-900-100-0001",
        bank_account="40817810000000000001",
        claim_amount_rub=650_000.0,
        policy_coverage_rub=500_000.0,
        policy_age_days=120,
    )
    res = evaluate_claim_pipeline(ev)
    assert res.is_fraud is True
    assert res.decision == ClaimDecision.REJECTED_FRAUD
    assert "RULE_EXCEEDS_POLICY_COVERAGE" in res.matched_rules


def test_duplicate_claim_rejected():
    ev = InsuranceClaimEvent(
        claim_id="test-dup-claim-1",
        policy_id="POL-DUP-1",
        client_id="CLT-DUP-1",
        object_id="VIN-DUP-1",
        phone="+7-900-100-0002",
        bank_account="40817810000000000002",
        claim_amount_rub=40_000.0,
        policy_coverage_rub=600_000.0,
        policy_age_days=180,
    )
    evaluate_claim_pipeline(ev)
    dup_res = evaluate_claim_pipeline(ev)
    assert dup_res.is_fraud is True
    assert "RULE_DUPLICATE_CLAIM_ID" in dup_res.matched_rules


def test_fraud_ring_detected_via_networkx_graph():
    shared_phone = "+7-999-888-7766"
    shared_bank = "40817810999988887777"
    shared_vin = "XW8RING000000001"
    for i in range(4):
        ev = InsuranceClaimEvent(
            claim_id=f"ring-test-{i}",
            policy_id=f"POL-RING-{i}",
            client_id=f"CLT-RING-{i}",
            object_id=shared_vin,
            phone=shared_phone,
            bank_account=shared_bank,
            repair_shop_id="sto_ring_test",
            claim_amount_rub=450_000.0,
            policy_coverage_rub=500_000.0,
            policy_age_days=5,
            incident_hour=2,
            is_weekend=True,
            has_police_report=False,
            prior_claims_90d=2,
        )
        res = evaluate_claim_pipeline(ev)

    assert res.graph_features.connected_component_size >= 4
    assert res.is_fraud is True
    assert res.decision == ClaimDecision.REJECTED_FRAUD

    graph_resp = client.get("/api/v1/claims/ring-test-3/graph")
    assert graph_resp.status_code == 200
    assert graph_resp.json()["nodes_count"] >= 5


def test_legitimate_claim_approved():
    ev = InsuranceClaimEvent(
        claim_id="test-legit-claim-1",
        policy_id="POL-LEG-1",
        client_id="CLT-LEG-1",
        object_id="VIN-LEG-1",
        phone="+7-905-222-3344",
        bank_account="40817810111122223333",
        claim_amount_rub=38_000.0,
        policy_coverage_rub=1_200_000.0,
        policy_age_days=240,
        incident_hour=13,
        is_weekend=False,
        has_police_report=True,
        prior_claims_90d=0,
    )
    res = evaluate_claim_pipeline(ev)
    assert res.is_fraud is False
    assert res.decision == ClaimDecision.APPROVED


def test_batch_and_investigator_alerts_endpoints():
    payload = {
        "claims": [
            {
                "claim_id": "batch-legit-1",
                "policy_id": "POL-B1",
                "client_id": "CLT-B1",
                "object_id": "VIN-B1",
                "phone": "+7-911-000-0001",
                "bank_account": "40817810000011110001",
                "claim_amount_rub": 45000.0,
                "policy_coverage_rub": 900000.0,
                "policy_age_days": 200,
            },
            {
                "claim_id": "batch-fraud-1",
                "policy_id": "POL-B2",
                "client_id": "CLT-B2",
                "object_id": "VIN-B2",
                "phone": "+7-911-000-0002",
                "bank_account": "40817810000011110002",
                "claim_amount_rub": 800000.0,
                "policy_coverage_rub": 500000.0,
                "policy_age_days": 4,
            },
        ]
    }
    resp = client.post("/api/v1/claims/batch", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert body["rejected_count"] >= 1

    alerts_resp = client.get("/api/v1/investigator/alerts")
    assert alerts_resp.status_code == 200
    assert len(alerts_resp.json()) >= 1


def test_strategy_switch_and_metrics():
    sw = client.post("/api/v1/strategy?mode=rules_only")
    assert sw.status_code == 200
    assert sw.json()["active_strategy"] == "rules_only"

    sw_back = client.post("/api/v1/strategy?mode=hybrid")
    assert sw_back.status_code == 200

    m = client.get("/api/v1/metrics")
    assert m.status_code == 200
    assert m.json()["total_claims"] >= 1
