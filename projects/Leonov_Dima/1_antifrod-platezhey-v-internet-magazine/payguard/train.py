"""Обучение и оценка: XGBoost против двух baseline (правила, логистическая регрессия).

Признаки считаются последовательно во времени тем же кодом, что и онлайн (build_features + UserState),
поэтому нет расхождения train/serving. Разбиение по времени: первые 70% — обучение, последние 30% — тест.
Запуск: python -m payguard.train
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import numpy as np

from .datagen import Generator
from .features import FEATURES, UserState, build_features
from .strategies import RulesStrategy

ROOT = Path(__file__).resolve().parent.parent


def featurize(txs):
    states: dict[str, UserState] = {}
    X, y, scen = [], [], []
    for t in txs:
        d = asdict(t)
        st = states.setdefault(t.user_id, UserState())
        f = build_features(d, st)
        X.append([f[k] for k in FEATURES])
        y.append(t.is_fraud)
        scen.append(t.scenario)
        st.update(d)
    return np.array(X, dtype=np.float32), np.array(y), np.array(scen)


def recall_at_fpr(y, s, fpr=0.01):
    neg = np.sort(s[y == 0])[::-1]
    thr = neg[int(len(neg) * fpr)]
    return float((s[y == 1] > thr).mean()), float(thr)


def metrics(y, s):
    from sklearn.metrics import average_precision_score, roc_auc_score

    r1, thr = recall_at_fpr(y, s)
    return {"roc_auc": float(roc_auc_score(y, s)), "pr_auc": float(average_precision_score(y, s)), "recall_at_fpr1": r1,
            "threshold_fpr1": thr}


def main(n: int = 80000) -> dict:
    import xgboost as xgb
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    txs = Generator(seed=7).stream(n)
    X, y, scen = featurize(txs)
    cut = int(len(y) * 0.7)
    Xtr, ytr, Xte, yte = X[:cut], y[:cut], X[cut:], y[cut:]
    out = {"n_train": int(cut), "n_test": int(len(y) - cut), "fraud_rate": float(y.mean()), "features": FEATURES, "models": {}}

    rules = RulesStrategy()
    s_rules = np.array([rules.score(dict(zip(FEATURES, r))) for r in Xte])
    out["models"]["rules (baseline)"] = metrics(yte, s_rules)

    sc = StandardScaler().fit(Xtr)
    lr = LogisticRegression(max_iter=2000, class_weight="balanced").fit(sc.transform(Xtr), ytr)
    s_lr = lr.predict_proba(sc.transform(Xte))[:, 1]
    out["models"]["logreg (baseline)"] = metrics(yte, s_lr)

    dtr = xgb.DMatrix(Xtr, label=ytr, feature_names=FEATURES)
    dte = xgb.DMatrix(Xte, label=yte, feature_names=FEATURES)
    params = {"objective": "binary:logistic", "eval_metric": "aucpr", "max_depth": 5, "eta": 0.08, "subsample": 0.9,
              "colsample_bytree": 0.9, "scale_pos_weight": float((ytr == 0).sum() / max(1, (ytr == 1).sum())) ** 0.5,
              "tree_method": "hist", "seed": 7}
    hist: dict = {}
    bst = xgb.train(params, dtr, num_boost_round=400, evals=[(dtr, "train"), (dte, "test")], early_stopping_rounds=40,
                    evals_result=hist, verbose_eval=False)
    s_x = bst.predict(dte, iteration_range=(0, bst.best_iteration + 1))
    out["models"]["xgboost"] = metrics(yte, s_x)
    out["xgboost_best_iteration"] = int(bst.best_iteration)
    out["recall_by_scenario"] = {sname: float((s_x[(scen[cut:] == sname)] >= 0.5).mean())
                                 for sname in ["stolen_card", "card_testing", "account_takeover", "friendly_fraud"]}
    pred = s_x >= 0.5
    out["at_0.5"] = {"precision": float((yte[pred] == 1).mean()), "recall": float(pred[yte == 1].mean()),
                     "flagged_share": float(pred.mean())}

    (ROOT / "models").mkdir(exist_ok=True)
    bst.save_model(str(ROOT / "models" / "xgb_fraud.json"))
    (ROOT / "models" / "xgb_fraud.json.meta").write_text(json.dumps({"version": "xgb-2026.11", "features": FEATURES}))
    (ROOT / "models" / "metrics.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    _plots(yte, {"XGBoost": s_x, "LogReg": s_lr, "Правила": s_rules}, bst, hist)
    return out


def _plots(y, scores, bst, hist):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.metrics import precision_recall_curve, roc_curve

    img = ROOT / "docs" / "img"
    img.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    for name, s in scores.items():
        p, r, _ = precision_recall_curve(y, s)
        ax[0].plot(r, p, label=name)
        fpr, tpr, _ = roc_curve(y, s)
        ax[1].plot(fpr, tpr, label=name)
    ax[0].set(xlabel="Recall", ylabel="Precision", title="Precision–Recall (тест)")
    ax[1].set(xlabel="FPR", ylabel="TPR", title="ROC (тест)", xscale="log", xlim=(1e-3, 1))
    for a in ax:
        a.grid(alpha=.3)
        a.legend()
    fig.tight_layout()
    fig.savefig(img / "pr_roc.png", dpi=130)
    plt.close(fig)
    imp = bst.get_score(importance_type="gain")
    items = sorted(imp.items(), key=lambda x: x[1])[-12:]
    fig, ax = plt.subplots(figsize=(7, 4.2))
    ax.barh([k for k, _ in items], [v for _, v in items], color="#438dd5")
    ax.set(title="XGBoost: важность признаков (gain)")
    fig.tight_layout()
    fig.savefig(img / "feature_importance.png", dpi=130)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(7, 3.8))
    ax.plot(hist["train"]["aucpr"], label="train")
    ax.plot(hist["test"]["aucpr"], label="test")
    ax.set(xlabel="итерация бустинга", ylabel="PR-AUC", title="Кривая обучения XGBoost")
    ax.grid(alpha=.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(img / "training_curve.png", dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, ensure_ascii=False))
