"""Обучение MONAI U-Net на синтетических МРТ и сравнение с пороговым baseline.

Данные: 110 объёмов для обучения (из них 10 без опухоли), 30 для теста, генерируются с фиксированным seed.
Лосс: DiceCE (MONAI), оптимизатор Adam, 2.5D-вход. Метрики на тесте: Dice, IoU, ошибка объёма (мл),
чувствительность/специфичность на уровне исследования (есть опухоль или нет).
Запуск: python -m tumorseg.train
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from .io import Volume
from .models import MODELS, ThresholdStrategy, UNetStrategy, build_unet, stack25d
from .preprocess import Pipeline
from .synth import SPACING, make_case

ROOT = Path(__file__).resolve().parent.parent


def dataset(seeds, with_empty=0):
    X, Y = [], []
    pre = Pipeline()
    for i, s in enumerate(seeds):
        v, m = make_case(s, tumor=i >= with_empty)
        X.append(stack25d(pre(Volume(v, SPACING)).data))
        Y.append(m.transpose(2, 0, 1)[:, None].astype(np.float32))
    return np.concatenate(X), np.concatenate(Y)


def dice(a, b):
    s = a.sum() + b.sum()
    return 1.0 if s == 0 else float(2 * (a & b).sum() / s)


def iou(a, b):
    u = (a | b).sum()
    return 1.0 if u == 0 else float((a & b).sum() / u)


def evaluate(strategy, cases):
    d, j, verr, det = [], [], [], []
    vml = np.prod(SPACING) / 1000
    for seed, has in cases:
        v, m = make_case(seed, tumor=has)
        p = strategy.segment(Volume(v, SPACING)).astype(bool)
        m = m.astype(bool)
        if has:
            d.append(dice(p, m))
            j.append(iou(p, m))
            verr.append(abs(p.sum() - m.sum()) * vml)
        det.append((has, p.sum() * vml > 0.5))
    tp = sum(1 for h, q in det if h and q)
    tn = sum(1 for h, q in det if not h and not q)
    return {"dice": float(np.mean(d)), "dice_median": float(np.median(d)), "iou": float(np.mean(j)),
            "volume_abs_error_ml": float(np.mean(verr)), "volume_abs_error_ml_median": float(np.median(verr)),
            "sensitivity": tp / max(1, sum(h for h, _ in det)), "specificity": tn / max(1, sum(1 - h for h, _ in det))}


def main(epochs: int = 22) -> dict:
    import torch
    from monai.losses import DiceCELoss

    torch.manual_seed(0)
    torch.set_num_threads(2)
    Xtr, Ytr = dataset(range(1000, 1110), with_empty=10)
    keep = (Ytr.reshape(len(Ytr), -1).sum(1) > 0) | (np.random.default_rng(0).random(len(Ytr)) < 0.35)  # недосэмплируем пустые срезы
    Xtr, Ytr = torch.from_numpy(Xtr[keep]), torch.from_numpy(Ytr[keep])
    net, loss_fn = build_unet(), DiceCELoss(sigmoid=True)
    opt = torch.optim.Adam(net.parameters(), lr=2e-3)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs)
    val_cases = [(s, True) for s in range(5000, 5010)]
    hist = []
    for ep in range(epochs):
        net.train()
        perm, tot, t0 = torch.randperm(len(Xtr)), 0.0, time.time()
        for i in range(0, len(perm), 32):
            idx = perm[i:i + 32]
            xb, yb = Xtr[idx], Ytr[idx]
            if np.random.rand() < 0.5:  # аугментация: отражение
                xb, yb = xb.flip(-1), yb.flip(-1)
            opt.zero_grad()
            loss = loss_fn(net(xb), yb)
            loss.backward()
            opt.step()
            tot += loss.item() * len(idx)
        sched.step()
        MODELS.mkdir(exist_ok=True)
        torch.save(net.state_dict(), MODELS / "unet_tumor.pt")
        vd = evaluate(UNetStrategy(), val_cases)["dice"]
        hist.append({"epoch": ep + 1, "train_loss": tot / len(perm), "val_dice": vd, "sec": round(time.time() - t0, 1)})
        print(hist[-1], flush=True)
    test = [(s, True) for s in range(9000, 9025)] + [(s, False) for s in range(9500, 9505)]
    out = {"train_slices": int(len(Xtr)), "epochs": epochs, "history": hist,
           "unet": evaluate(UNetStrategy(), test), "threshold (baseline)": evaluate(ThresholdStrategy(), test),
           "params": int(sum(p.numel() for p in net.parameters()))}
    (MODELS / "metrics.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    _plots(hist)
    return out


def _plots(hist):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from .viz import overlay_png

    img = ROOT / "docs" / "img"
    img.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(7, 3.8))
    ax.plot([h["epoch"] for h in hist], [h["train_loss"] for h in hist], "o-", label="train DiceCE loss")
    ax2 = ax.twinx()
    ax2.plot([h["epoch"] for h in hist], [h["val_dice"] for h in hist], "s-", color="#c0582a", label="val Dice")
    ax.set(xlabel="эпоха", ylabel="loss", title="Обучение U-Net")
    ax2.set_ylabel("Dice")
    fig.legend(loc="center right")
    ax.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(img / "training_curve.png", dpi=130)
    plt.close(fig)
    s = UNetStrategy()
    rows = []
    for seed in (9001, 9004, 9010):
        v, m = make_case(seed)
        p = s.segment(Volume(v, SPACING))
        z = int(np.argmax(m.sum((0, 1))))
        rows.append((v, m, p, z))
    fig, ax = plt.subplots(3, 3, figsize=(9, 9))
    for r, (v, m, p, z) in enumerate(rows):
        ax[r, 0].imshow(v[:, :, z].T, cmap="gray")
        ax[r, 1].imshow(v[:, :, z].T, cmap="gray")
        ax[r, 1].contour(m[:, :, z].T, levels=[0.5], colors="lime")
        ax[r, 2].imshow(v[:, :, z].T, cmap="gray")
        ax[r, 2].contour(p[:, :, z].T, levels=[0.5], colors="red")
    for a, t in zip(ax[0], ["МРТ (FLAIR)", "Разметка", "U-Net"]):
        a.set_title(t)
    for a in ax.ravel():
        a.axis("off")
    fig.tight_layout()
    fig.savefig(img / "examples.png", dpi=110)
    plt.close(fig)


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, ensure_ascii=False))
