"""Визуализация: PNG-срез МРТ с наложенной маской опухоли (для API и отчёта)."""
from __future__ import annotations

import io

import numpy as np


def overlay_png(vol: np.ndarray, mask: np.ndarray | None, z: int | None = None) -> bytes:
    from PIL import Image

    if z is None:
        z = int(np.argmax(mask.sum((0, 1)))) if mask is not None and mask.any() else vol.shape[2] // 2
    sl = vol[:, :, z].T.astype(np.float32)
    lo, hi = np.percentile(sl, 1), np.percentile(sl, 99.5)
    g = np.clip((sl - lo) / (hi - lo + 1e-6) * 255, 0, 255).astype(np.uint8)
    rgb = np.stack([g, g, g], -1)
    if mask is not None:
        m = mask[:, :, z].T.astype(bool)
        rgb[m] = (0.55 * rgb[m] + 0.45 * np.array([255, 40, 40])).astype(np.uint8)
    im = Image.fromarray(rgb).resize((rgb.shape[1] * 4, rgb.shape[0] * 4), Image.NEAREST)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()
