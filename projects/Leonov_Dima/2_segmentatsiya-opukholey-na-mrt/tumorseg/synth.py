"""Синтетические МРТ головного мозга (FLAIR-подобный контраст) с опухолью и разметкой.

Реальные датасеты (BraTS) требуют регистрации и лицензии, поэтому для воспроизводимости
используется фантом: эллипсоид мозга с текстурой серого/белого вещества, желудочки,
опухоль неправильной формы (ядро + перифокальный отёк), поле неоднородности (bias field) и шум Райса.
Маска: 1 = опухоль (ядро + отёк). Размер 96×96×24, шаг 1×1×3 мм.
"""
from __future__ import annotations

import numpy as np

SHAPE = (96, 96, 24)
SPACING = (1.0, 1.0, 3.0)


def _blob(shape, center, radii, rng, irregular=0.35):
    zz, yy, xx = np.meshgrid(*[np.arange(s) for s in shape], indexing="ij")
    pts = np.stack([zz - center[0], yy - center[1], xx - center[2]], -1) / np.array(radii)
    r = np.linalg.norm(pts, axis=-1)
    theta, phi = np.arctan2(pts[..., 1], pts[..., 2]), np.arctan2(pts[..., 0], np.hypot(pts[..., 1], pts[..., 2]) + 1e-6)
    wobble = 1 + irregular * (np.sin(3 * theta + rng.uniform(0, 6)) * 0.5 + np.sin(5 * phi + rng.uniform(0, 6)) * 0.3
                              + np.cos(2 * theta + 4 * phi) * 0.2)
    return r <= wobble


def make_case(seed: int, tumor: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """Возвращает (volume[x, y, z] float32, mask[x, y, z] uint8)."""
    rng = np.random.default_rng(seed)
    sx, sy, sz = SHAPE
    shape = (sz, sy, sx)  # строим в порядке z, y, x
    brain = _blob(shape, (sz / 2, sy / 2, sx / 2), (sz * 0.46, sy * rng.uniform(0.36, 0.42), sx * rng.uniform(0.32, 0.38)), rng, 0.04)
    wm = _blob(shape, (sz / 2, sy / 2, sx / 2), (sz * 0.35, sy * 0.28, sx * 0.24), rng, 0.15) & brain
    vent = (_blob(shape, (sz / 2, sy / 2 - 3, sx / 2 - 5), (sz * 0.2, 9, 3), rng, 0.1)
            | _blob(shape, (sz / 2, sy / 2 - 3, sx / 2 + 5), (sz * 0.2, 9, 3), rng, 0.1)) & brain
    img = np.zeros(shape, np.float32)
    img[brain] = 0.55
    img[wm] = 0.45
    img[vent] = 0.12
    img += brain * rng.normal(0, 0.035, shape).astype(np.float32)
    mask = np.zeros(shape, np.uint8)
    if tumor:
        for _ in range(rng.choice([1, 1, 1, 2])):
            c = (rng.uniform(sz * 0.3, sz * 0.7), rng.uniform(sy * 0.28, sy * 0.72), rng.uniform(sx * 0.3, sx * 0.7))
            rad = rng.uniform(4, 13)
            core = _blob(shape, c, (rad / 3 * rng.uniform(0.7, 1.2), rad, rad * rng.uniform(0.7, 1.3)), rng) & brain
            edema = _blob(shape, c, (rad / 3 * 1.5, rad * 1.6, rad * 1.6), rng, 0.45) & brain
            img[edema] = np.maximum(img[edema], 0.68 + rng.normal(0, 0.03))
            img[core] = 0.82 + rng.normal(0, 0.04, core.sum())
            mask[edema | core] = 1
    # МР-подобные «ловушки» для простых методов: яркие сосуды/артефакты, не являющиеся опухолью
    for _ in range(rng.integers(2, 5)):
        c = (rng.uniform(0, sz), rng.uniform(sy * 0.2, sy * 0.8), rng.uniform(sx * 0.2, sx * 0.8))
        art = _blob(shape, c, (1, rng.uniform(1, 2.5), rng.uniform(1, 2.5)), rng, 0.2) & brain & (mask == 0)
        img[art] = 0.8
    zz, yy, xx = np.meshgrid(*[np.linspace(-1, 1, s) for s in shape], indexing="ij")
    bias = 1 + rng.uniform(-0.18, 0.18) * xx + rng.uniform(-0.18, 0.18) * yy + rng.uniform(-0.1, 0.1) * zz
    img = img * bias
    noise = rng.normal(0, 0.03, (2,) + shape)
    img = np.sqrt((img + noise[0]) ** 2 + noise[1] ** 2)  # шум Райса, как в магнитуде МР-сигнала
    scale = rng.uniform(600, 1400)  # разные сканеры дают разную шкалу интенсивностей
    vol = (img * scale).astype(np.float32).transpose(2, 1, 0)
    return vol, mask.transpose(2, 1, 0)


def save_nifti(path, vol, spacing=SPACING):
    import nibabel as nib

    aff = np.diag(list(spacing) + [1.0])
    nib.save(nib.Nifti1Image(vol, aff), str(path))
