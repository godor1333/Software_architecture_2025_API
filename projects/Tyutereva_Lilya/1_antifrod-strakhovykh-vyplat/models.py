import time
import uuid
from enum import Enum
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class ClaimDecision(str, Enum):
    APPROVED = "APPROVED"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    REJECTED_FRAUD = "REJECTED_FRAUD"


class InsuranceClaimEvent(BaseModel):
    claim_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    policy_id: str
    client_id: str
    object_id: str  # VIN автомобиля / кадастровый номер / номер объекта
    phone: str
    bank_account: str
    repair_shop_id: str = "shop_default"
    insurance_type: str = "KASKO"  # KASKO, OSAGO, PROPERTY, HEALTH
    claim_amount_rub: float = Field(..., gt=0)
    policy_coverage_rub: float = Field(..., gt=0)
    policy_age_days: int = Field(..., ge=0)
    incident_hour: int = Field(14, ge=0, le=23)
    is_weekend: bool = False
    has_police_report: bool = True
    prior_claims_90d: int = Field(0, ge=0)
    timestamp: float = Field(default_factory=time.time)


class GraphFeatures(BaseModel):
    connected_component_size: int
    shared_object_degree: int
    prior_fraud_neighbors: int
    shared_bank_or_phone_links: int
    graph_risk_score: float = Field(..., ge=0.0, le=1.0)


class ClaimEvaluationResult(BaseModel):
    claim_id: str
    policy_id: str
    client_id: str
    is_fraud: bool
    fraud_score: float = Field(..., ge=0.0, le=1.0)
    decision: ClaimDecision
    primary_reason: str
    matched_rules: List[str] = []
    graph_features: GraphFeatures
    features_used: Dict[str, float] = {}
    evaluated_at: float = Field(default_factory=time.time)
    processing_time_ms: float = 0.0


class BatchClaimsRequest(BaseModel):
    claims: List[InsuranceClaimEvent]


class BatchClaimsResponse(BaseModel):
    total: int
    approved_count: int
    review_count: int
    rejected_count: int
    results: List[ClaimEvaluationResult]


class InvestigatorAlert(BaseModel):
    alert_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    claim_id: str
    client_id: str
    object_id: str
    fraud_score: float
    decision: ClaimDecision
    reason: str
    linked_entities: List[str] = []
    created_at: float = Field(default_factory=time.time)


class AntifraudServiceMetrics(BaseModel):
    total_claims: int
    rejected_fraud_count: int
    manual_review_count: int
    fraud_rate_percentage: float
    avg_latency_ms: float
    graph_nodes_count: int
    graph_edges_count: int
    alerts_generated: int
