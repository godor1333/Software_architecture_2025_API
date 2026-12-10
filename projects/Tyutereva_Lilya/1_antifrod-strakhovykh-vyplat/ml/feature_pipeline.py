from typing import Dict, List
import numpy as np
from models import GraphFeatures, InsuranceClaimEvent

FEATURE_NAMES: List[str] = [
    "claim_to_coverage_ratio",
    "claim_amount_log",
    "policy_age_days",
    "early_policy_flag",
    "prior_claims_90d",
    "night_incident_flag",
    "is_weekend",
    "no_police_report_flag",
    "connected_component_size",
    "shared_object_degree",
    "shared_bank_or_phone_links",
    "prior_fraud_neighbors",
    "graph_risk_score",
]


class ClaimFeaturePipeline:
    """Извлекает табличные и графовые признаки из страховой заявки."""

    def extract_dict(self, event: InsuranceClaimEvent, gf: GraphFeatures) -> Dict[str, float]:
        ratio = min(1.5, float(event.claim_amount_rub) / max(1.0, float(event.policy_coverage_rub)))
        early_flag = 1.0 if event.policy_age_days <= 14 else 0.0
        night_flag = 1.0 if (event.incident_hour <= 5 or event.incident_hour >= 23) else 0.0
        no_police = 0.0 if event.has_police_report else 1.0

        return {
            "claim_to_coverage_ratio": round(ratio, 4),
            "claim_amount_log": round(float(np.log1p(event.claim_amount_rub)), 4),
            "policy_age_days": float(event.policy_age_days),
            "early_policy_flag": early_flag,
            "prior_claims_90d": float(event.prior_claims_90d),
            "night_incident_flag": night_flag,
            "is_weekend": 1.0 if event.is_weekend else 0.0,
            "no_police_report_flag": no_police,
            "connected_component_size": float(gf.connected_component_size),
            "shared_object_degree": float(gf.shared_object_degree),
            "shared_bank_or_phone_links": float(gf.shared_bank_or_phone_links),
            "prior_fraud_neighbors": float(gf.prior_fraud_neighbors),
            "graph_risk_score": float(gf.graph_risk_score),
        }

    def to_vector(self, features: Dict[str, float]) -> np.ndarray:
        return np.array([[features[name] for name in FEATURE_NAMES]], dtype=float)
