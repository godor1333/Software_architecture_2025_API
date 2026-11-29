import random
import uuid
from models import InsuranceClaimEvent
from api.main import evaluate_claim_pipeline, fraud_graph, repository


def run_claims_stream_demo(n_events: int = 25, seed: int = 42) -> None:
    random.seed(seed)
    print("=" * 72)
    print(f"  Симуляция потока страховых заявок Kafka ({n_events} событий)")
    print("=" * 72)

    ring_phone = "+7-999-555-01-99"
    ring_bank = "40817810900000123456"
    ring_shop = "sto_dubious_77"
    shared_vin = "XW8ZZZ5NZMG004321"

    for idx in range(1, n_events + 1):
        # Внедряем мошенническое кольцо и инсценировки в ~28% заявок
        is_ring = idx in (4, 8, 12, 16, 20)
        is_staged = idx in (6, 15, 23)

        if is_ring:
            ev = InsuranceClaimEvent(
                claim_id=f"CLM-RING-{idx:03d}",
                policy_id=f"POL-{1000 + idx}",
                client_id=f"CLT-RING-{idx}",
                object_id=shared_vin if idx in (4, 8, 12) else f"VIN-RING-{idx}",
                phone=ring_phone,
                bank_account=ring_bank,
                repair_shop_id=ring_shop,
                insurance_type="KASKO",
                claim_amount_rub=420_000.0 + idx * 10_000,
                policy_coverage_rub=500_000.0,
                policy_age_days=9,
                incident_hour=2,
                is_weekend=True,
                has_police_report=False,
                prior_claims_90d=2,
            )
        elif is_staged:
            ev = InsuranceClaimEvent(
                claim_id=f"CLM-STG-{idx:03d}",
                policy_id=f"POL-{2000 + idx}",
                client_id=f"CLT-STG-{idx}",
                object_id=f"VIN-STG-{idx}",
                phone=f"+7-916-000-{idx:04d}",
                bank_account=f"4081781000000000{idx:04d}",
                repair_shop_id="sto_partner_12",
                insurance_type="OSAGO",
                claim_amount_rub=390_000.0,
                policy_coverage_rub=400_000.0,
                policy_age_days=5,
                incident_hour=23,
                is_weekend=True,
                has_police_report=False,
                prior_claims_90d=1,
            )
        else:
            ev = InsuranceClaimEvent(
                claim_id=f"CLM-OK-{idx:03d}",
                policy_id=f"POL-{3000 + idx}",
                client_id=f"CLT-{idx}",
                object_id=f"VIN-OK-{uuid.uuid4().hex[:6]}",
                phone=f"+7-903-111-{idx:04d}",
                bank_account=f"4081781022220000{idx:04d}",
                repair_shop_id="shop_default",
                insurance_type="KASKO",
                claim_amount_rub=round(random.uniform(25_000, 140_000), 2),
                policy_coverage_rub=900_000.0,
                policy_age_days=random.randint(60, 320),
                incident_hour=random.randint(9, 19),
                is_weekend=False,
                has_police_report=True,
                prior_claims_90d=0,
            )

        res = evaluate_claim_pipeline(ev)
        print(
            f"[{idx:02d}] {res.decision.value:<15} | Score={res.fraud_score:.2f} | "
            f"Comp={res.graph_features.connected_component_size} | "
            f"{res.claim_id} | {res.primary_reason[:46]}"
        )

    nodes, edges = fraud_graph.stats()
    m = repository.get_metrics(nodes, edges)
    print("\n" + "=" * 72)
    print("  Итоговая сводка по потоку страховых заявок")
    print("=" * 72)
    print(f"Всего заявок обработано:   {m.total_claims}")
    print(f"Отклонено (REJECTED_FRAUD): {m.rejected_fraud_count}")
    print(f"На ручную проверку:        {m.manual_review_count}")
    print(f"Доля фрода:                {m.fraud_rate_percentage:.1f}%")
    print(f"Средняя задержка:          {m.avg_latency_ms:.2f} мс")
    print(f"Граф NetworkX:             {m.graph_nodes_count} узлов, {m.graph_edges_count} рёбер")
    print(f"Сгенерировано алертов СИБ: {m.alerts_generated}")
    print("=" * 72)


if __name__ == "__main__":
    run_claims_stream_demo()
