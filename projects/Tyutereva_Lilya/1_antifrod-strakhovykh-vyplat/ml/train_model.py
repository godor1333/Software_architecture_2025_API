import json
import os
import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline

from ml.feature_pipeline import FEATURE_NAMES

try:
    import lightgbm as lgb
    HAS_LGBM = True
except ImportError:
    HAS_LGBM = False


def generate_synthetic_claims_dataset(n_samples: int = 16000, random_state: int = 42) -> pd.DataFrame:
    """Генерирует синтетический датасет страховых заявок с графовыми и финансовыми аномалиями."""
    rng = np.random.default_rng(random_state)
    rows = []

    for _ in range(n_samples):
        is_fraud = 1 if rng.random() < 0.14 else 0

        if is_fraud:
            fraud_pattern = rng.choice(["fraud_ring", "staged_accident", "early_inflated", "stealth_fraud"])
            if fraud_pattern == "fraud_ring":
                ratio = rng.uniform(0.45, 1.02)
                amount = rng.uniform(140_000, 950_000)
                age_days = int(rng.integers(5, 220))
                prior_90d = int(rng.integers(0, 4))
                hour = int(rng.choice([1, 2, 3, 14, 18, 23]))
                weekend = bool(rng.random() < 0.45)
                no_police = bool(rng.random() < 0.45)
                comp_size = int(rng.integers(2, 8))
                obj_deg = int(rng.integers(0, 3))
                pb_links = int(rng.integers(1, 5))
                fraud_nbrs = int(rng.integers(0, 3))
            elif fraud_pattern == "staged_accident":
                ratio = rng.uniform(0.50, 1.08)
                amount = rng.uniform(180_000, 1_200_000)
                age_days = int(rng.integers(2, 90))
                prior_90d = int(rng.integers(0, 3))
                hour = int(rng.choice([0, 1, 2, 3, 4, 21, 23]))
                weekend = bool(rng.random() < 0.60)
                no_police = bool(rng.random() < 0.55)
                comp_size = int(rng.integers(1, 4))
                obj_deg = int(rng.integers(0, 2))
                pb_links = int(rng.integers(0, 2))
                fraud_nbrs = int(rng.integers(0, 2))
            elif fraud_pattern == "early_inflated":
                ratio = rng.uniform(0.60, 1.05)
                amount = rng.uniform(120_000, 750_000)
                age_days = int(rng.integers(1, 25))
                prior_90d = int(rng.integers(0, 2))
                hour = int(rng.integers(0, 24))
                weekend = bool(rng.random() < 0.4)
                no_police = bool(rng.random() < 0.4)
                comp_size = int(rng.integers(1, 3))
                obj_deg = 0
                pb_links = int(rng.integers(0, 2))
                fraud_nbrs = 0
            else:  # stealth_fraud — маскируется под обычную заявку с нелинейными признаками
                ratio = rng.uniform(0.25, 0.70)
                amount = rng.uniform(70_000, 420_000)
                age_days = int(rng.integers(10, 160))
                prior_90d = int(rng.choice([0, 1, 2], p=[0.4, 0.4, 0.2]))
                hour = int(rng.integers(8, 22))
                weekend = bool(rng.random() < 0.35)
                no_police = bool(rng.random() < 0.35)
                comp_size = int(rng.choice([1, 2, 3], p=[0.4, 0.4, 0.2]))
                obj_deg = int(rng.choice([0, 1], p=[0.6, 0.4]))
                pb_links = int(rng.choice([0, 1], p=[0.5, 0.5]))
                fraud_nbrs = 0
        else:
            ratio = rng.beta(2.2, 5.5)
            amount = rng.uniform(15_000, 480_000)
            age_days = int(rng.integers(5, 365))
            prior_90d = int(rng.choice([0, 1, 2], p=[0.80, 0.16, 0.04]))
            hour = int(rng.integers(6, 24))
            weekend = bool(rng.random() < 0.28)
            no_police = bool(rng.random() < 0.18)
            comp_size = int(rng.choice([1, 2, 3], p=[0.82, 0.14, 0.04]))
            obj_deg = 1 if rng.random() < 0.08 else 0
            pb_links = 1 if rng.random() < 0.06 else 0
            fraud_nbrs = 0

        early_flag = 1.0 if age_days <= 14 else 0.0
        night_flag = 1.0 if (hour <= 5 or hour >= 23) else 0.0
        graph_risk = min(
            1.0,
            (0.12 * max(0, comp_size - 1))
            + (0.15 * obj_deg)
            + (0.18 * pb_links)
            + (0.25 * fraud_nbrs),
        )

        rows.append({
            "claim_to_coverage_ratio": float(round(ratio, 4)),
            "claim_amount_log": float(round(np.log1p(amount), 4)),
            "policy_age_days": float(age_days),
            "early_policy_flag": early_flag,
            "prior_claims_90d": float(prior_90d),
            "night_incident_flag": night_flag,
            "is_weekend": 1.0 if weekend else 0.0,
            "no_police_report_flag": 1.0 if no_police else 0.0,
            "connected_component_size": float(comp_size),
            "shared_object_degree": float(obj_deg),
            "shared_bank_or_phone_links": float(pb_links),
            "prior_fraud_neighbors": float(fraud_nbrs),
            "graph_risk_score": float(round(graph_risk, 4)),
            "is_fraud": is_fraud,
        })

    return pd.DataFrame(rows)


def train_and_evaluate() -> dict:
    current_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(current_dir)
    df = generate_synthetic_claims_dataset(n_samples=16000, random_state=42)

    X = df[FEATURE_NAMES]
    y = df["is_fraud"]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=42, stratify=y
    )

    # 1. Baseline: Logistic Regression
    baseline_model = Pipeline([
        ("scaler", StandardScaler()),
        ("clf", LogisticRegression(max_iter=1000, random_state=42)),
    ])
    baseline_model.fit(X_train, y_train)
    base_proba = baseline_model.predict_proba(X_test)[:, 1]
    base_pred = (base_proba >= 0.5).astype(int)

    # 2. Main Model: LightGBM (если установлен) или HistGradientBoostingClassifier (LightGBM-алгоритм в scikit-learn)
    if HAS_LGBM:
        main_model_name = "LightGBM Classifier"
        main_model = lgb.LGBMClassifier(
            n_estimators=160,
            max_depth=6,
            learning_rate=0.06,
            subsample=0.85,
            colsample_bytree=0.85,
            class_weight="balanced",
            random_state=42,
            verbose=-1,
        )
    else:
        main_model_name = "HistGradientBoosting (LightGBM-compatible)"
        main_model = HistGradientBoostingClassifier(
            max_iter=180,
            max_depth=6,
            learning_rate=0.06,
            l2_regularization=1.0,
            class_weight="balanced",
            random_state=42,
        )

    main_model.fit(X_train, y_train)
    main_proba = main_model.predict_proba(X_test)[:, 1]
    main_pred = (main_proba >= 0.5).astype(int)

    cm = confusion_matrix(y_test, main_pred)

    metrics = {
        "dataset_size": len(df),
        "fraud_share": round(float(y.mean()), 4),
        "main_model_name": main_model_name,
        "baseline": {
            "model": "LogisticRegression",
            "roc_auc": round(float(roc_auc_score(y_test, base_proba)), 4),
            "pr_auc": round(float(average_precision_score(y_test, base_proba)), 4),
            "f1": round(float(f1_score(y_test, base_pred)), 4),
            "precision": round(float(precision_score(y_test, base_pred)), 4),
            "recall": round(float(recall_score(y_test, base_pred)), 4),
        },
        "main_model": {
            "model": main_model_name,
            "roc_auc": round(float(roc_auc_score(y_test, main_proba)), 4),
            "pr_auc": round(float(average_precision_score(y_test, main_proba)), 4),
            "f1": round(float(f1_score(y_test, main_pred)), 4),
            "precision": round(float(precision_score(y_test, main_pred)), 4),
            "recall": round(float(recall_score(y_test, main_pred)), 4),
            "confusion_matrix": {
                "tn": int(cm[0, 0]),
                "fp": int(cm[0, 1]),
                "fn": int(cm[1, 0]),
                "tp": int(cm[1, 1]),
            },
        },
    }

    joblib.dump(main_model, os.path.join(current_dir, "model.joblib"))
    with open(os.path.join(current_dir, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    # Построение ROC и PR кривых для отчёта
    fig_dir = os.path.join(project_dir, "reports", "figures")
    os.makedirs(fig_dir, exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4))

    fpr_b, tpr_b, _ = roc_curve(y_test, base_proba)
    fpr_m, tpr_m, _ = roc_curve(y_test, main_proba)
    axes[0].plot(fpr_b, tpr_b, label=f"Baseline LogReg (AUC={metrics['baseline']['roc_auc']:.4f})", linestyle="--")
    axes[0].plot(fpr_m, tpr_m, label=f"GradientBoosting (AUC={metrics['main_model']['roc_auc']:.4f})", linewidth=2)
    axes[0].plot([0, 1], [0, 1], color="gray", linestyle=":")
    axes[0].set_title("ROC Curve — Insurance Antifraud")
    axes[0].set_xlabel("False Positive Rate")
    axes[0].set_ylabel("True Positive Rate")
    axes[0].legend(loc="lower right")
    axes[0].grid(alpha=0.3)

    prec_b, rec_b, _ = precision_recall_curve(y_test, base_proba)
    prec_m, rec_m, _ = precision_recall_curve(y_test, main_proba)
    axes[1].plot(rec_b, prec_b, label=f"Baseline LogReg (AP={metrics['baseline']['pr_auc']:.4f})", linestyle="--")
    axes[1].plot(rec_m, prec_m, label=f"GradientBoosting (AP={metrics['main_model']['pr_auc']:.4f})", linewidth=2)
    axes[1].set_title("Precision-Recall Curve")
    axes[1].set_xlabel("Recall")
    axes[1].set_ylabel("Precision")
    axes[1].legend(loc="lower left")
    axes[1].grid(alpha=0.3)

    plt.tight_layout()
    plt.savefig(os.path.join(fig_dir, "roc_pr_curves.png"), dpi=150)
    plt.close(fig)

    print("Training complete. Metrics:", json.dumps(metrics, ensure_ascii=False, indent=2))
    return metrics


if __name__ == "__main__":
    train_and_evaluate()
