"""Обучение модели отказов и сравнение с baseline.

Данные: 40 станков × 75 суток поминутной телеметрии (≈4,3 млн показаний), признаки каждые 10 минут.
Разбиение по станкам: 28 — обучение, 12 — тест (модель проверяется на станках, которых не видела).
Метрики по окнам: ROC-AUC, PR-AUC; по событиям: доля отказов, предсказанных заранее (тревога в течение 24 ч до отказа),
медианное время упреждения, ложные тревоги на станок в месяц (эпизоды тревоги вне 24 ч до отказа, cooldown 6 ч).
Запуск: python -m machinewatch.train
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .datagen import HORIZON_H, fleet, label, simulate
from .features import FEATURES, WindowState
from .models import MODELS, ThresholdRule

ROOT = Path(__file__).resolve().parent.parent
DAYS, STEP = 75, 10


def build(specs, seed0):
    X, y, meta = [], [], []
    for i, sp in enumerate(specs):
        recs, fails = simulate(sp, DAYS * 1440, seed=seed0 + i)
        lab = label(recs, fails)
        st = WindowState()
        fail_ts = [1_790_000_000.0 + f * 60 for f in fails]
        for k, r in enumerate(recs):
            st.add(r)
            if k % STEP == 0 and st.ready():
                f = st.features()
                X.append([f[c] for c in FEATURES])
                y.append(lab[k])
                meta.append((sp.machine_id, r["ts"]))
        meta_f = {sp.machine_id: fail_ts}
        if i == 0:
            build.fails = {}
        build.fails.update(meta_f)
    return np.array(X, np.float32), np.array(y), meta


def event_metrics(scores, meta, fails, thr, cooldown_h=6):
    by_m: dict[str, list] = {}
    for s, (m, ts) in zip(scores, meta):
        by_m.setdefault(m, []).append((ts, s))
    caught, leads, false_alarms, months = 0, [], 0, 0.0
    n_fail = 0
    for m, rows in by_m.items():
        rows.sort()
        months += (rows[-1][0] - rows[0][0]) / (30 * 86400)
        fts = fails.get(m, [])
        alerts, last = [], -1e18
        for ts, s in rows:
            if s >= thr and ts - last > cooldown_h * 3600:
                alerts.append(ts)
                last = ts
            elif s >= thr:
                last = ts
        for f in fts:
            if f > rows[-1][0] or f < rows[0][0]:
                continue
            n_fail += 1
            pre = [a for a in alerts if f - HORIZON_H * 3600 < a <= f]
            if pre:
                caught += 1
                leads.append((f - min(pre)) / 3600)
        false_alarms += sum(1 for a in alerts if not any(f - HORIZON_H * 3600 < a <= f for f in fts))
    return {"failures": n_fail, "caught_share": round(caught / max(1, n_fail), 3),
            "median_lead_time_h": round(float(np.median(leads)), 1) if leads else None,
            "false_alarms_per_machine_month": round(false_alarms / max(months, 1e-9), 2)}  # months — сумма по станкам


def main():
    import xgboost as xgb
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score, f1_score, roc_auc_score
    from sklearn.preprocessing import StandardScaler

    specs = fleet(40, seed=1)
    Xtr, ytr, mtr = build(specs[:28], 100)
    fails = dict(build.fails)
    Xte, yte, mte = build(specs[28:], 500)
    fails.update(build.fails)
    out = {"machines_train": 28, "machines_test": 12, "days": DAYS, "windows_train": int(len(ytr)), "windows_test": int(len(yte)),
           "positive_share": round(float(ytr.mean()), 4), "horizon_h": HORIZON_H, "features": FEATURES, "models": {}}

    def report(name, s, thr):
        out["models"][name] = {"roc_auc": round(float(roc_auc_score(yte, s)), 4), "pr_auc": round(float(average_precision_score(yte, s)), 4),
                               "f1_at_thr": round(float(f1_score(yte, s >= thr)), 4), "threshold": round(float(thr), 3),
                               **event_metrics(s, mte, fails, thr)}

    rule = ThresholdRule()
    s_rule = np.array(rule.predict([dict(zip(FEATURES, r)) for r in Xte]))
    report("порог по вибрации (baseline)", s_rule, 0.5)
    sc = StandardScaler().fit(Xtr)
    lr = LogisticRegression(max_iter=3000, class_weight="balanced").fit(sc.transform(Xtr), ytr)
    s_lr = lr.predict_proba(sc.transform(Xte))[:, 1]
    report("логистическая регрессия (baseline)", s_lr, 0.5)
    cut = int(len(ytr) * 0.85)  # валидация — последние станки обучающей части (для early stopping и порога)
    dtr = xgb.DMatrix(Xtr[:cut], ytr[:cut], feature_names=FEATURES)
    dva = xgb.DMatrix(Xtr[cut:], ytr[cut:], feature_names=FEATURES)
    params = {"objective": "binary:logistic", "eval_metric": "aucpr", "max_depth": 5, "eta": 0.05, "subsample": 0.8,
              "colsample_bytree": 0.8, "min_child_weight": 5, "tree_method": "hist", "seed": 1}
    hist: dict = {}
    bst = xgb.train(params, dtr, 600, evals=[(dtr, "train"), (dva, "valid")], early_stopping_rounds=50, evals_result=hist,
                    verbose_eval=False)
    s_va = bst.predict(dva, iteration_range=(0, bst.best_iteration + 1))
    thr = max(np.linspace(0.2, 0.8, 25), key=lambda t: f1_score(ytr[cut:], s_va >= t))
    bst = xgb.train(params, xgb.DMatrix(Xtr, ytr, feature_names=FEATURES), bst.best_iteration + 1)
    s_x = bst.predict(xgb.DMatrix(Xte, feature_names=FEATURES))
    report("XGBoost", s_x, thr)
    MODELS.mkdir(exist_ok=True)
    bst.save_model(str(MODELS / "xgb_failure.json"))
    (MODELS / "model_meta.json").write_text(json.dumps({"version": "xgb-failure-2026.11", "threshold": round(float(thr), 3),
                                                        "features": FEATURES, "horizon_h": HORIZON_H}))
    (MODELS / "metrics.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    _plots(bst, hist, specs[28], s_x, mte, fails, thr)
    return out


def _plots(bst, hist, spec, s_x, meta, fails, thr):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    img = ROOT / "docs" / "img"
    img.mkdir(parents=True, exist_ok=True)
    imp = sorted(bst.get_score(importance_type="gain").items(), key=lambda x: x[1])[-12:]
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.barh([k for k, _ in imp], [v for _, v in imp], color="#438dd5")
    ax.set_title("XGBoost: важность признаков (gain)")
    fig.tight_layout()
    fig.savefig(img / "feature_importance.png", dpi=130)
    plt.close(fig)
    m = spec.machine_id
    pts = [(ts, s) for s, (mm, ts) in zip(s_x, meta) if mm == m]
    t0 = pts[0][0]
    recs, _ = simulate(spec, DAYS * 1440, seed=500)
    fig, ax = plt.subplots(2, 1, figsize=(11, 5.5), sharex=True)
    ax[0].plot([(r["ts"] - t0) / 86400 for r in recs[::10]], [r["vibration"] for r in recs[::10]], lw=0.5, color="#555")
    ax[0].set_ylabel("вибрация, мм/с")
    ax[1].plot([(t - t0) / 86400 for t, _ in pts], [s for _, s in pts], lw=0.8, color="#438dd5")
    ax[1].axhline(thr, color="#c0582a", ls="--", lw=1, label=f"порог тревоги {thr:.2f}")
    for f in fails.get(m, []):
        for a in ax:
            a.axvline((f - t0) / 86400, color="red", lw=1.2)
    ax[1].set(ylabel="P(отказ за 24 ч)", xlabel="сутки (красные линии — отказы)")
    ax[1].legend()
    ax[0].set_title(f"Станок {m} (тестовый): телеметрия и прогноз модели")
    fig.tight_layout()
    fig.savefig(img / "machine_timeline.png", dpi=120)
    plt.close(fig)


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, ensure_ascii=False))
