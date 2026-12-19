"""Strategy: алгоритмы сегментации с общим интерфейсом segment(volume) -> бинарная маска [x, y, z].

UNetStrategy      — MONAI 2D U-Net, вход 2.5D (срез + соседние срезы как 3 канала), постобработка компонент;
ThresholdStrategy — baseline: порог по нормализованной интенсивности + удаление мелких компонент.
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path

import numpy as np
from scipy import ndimage

from .io import Volume
from .preprocess import Pipeline, brain_mask

MODELS = Path(__file__).resolve().parent.parent / "models"


def remove_small(mask: np.ndarray, min_voxels: int = 60) -> np.ndarray:
    lab, n = ndimage.label(mask)
    if n == 0:
        return mask.astype(np.uint8)
    sizes = ndimage.sum(mask, lab, range(1, n + 1))
    keep = np.isin(lab, np.where(sizes >= min_voxels)[0] + 1)
    return keep.astype(np.uint8)


def stack25d(x: np.ndarray) -> np.ndarray:
    """[X, Y, Z] → [Z, 3, X, Y]: каждый срез с соседями сверху и снизу."""
    p = np.pad(x, ((0, 0), (0, 0), (1, 1)), mode="edge")
    return np.stack([p[:, :, :-2], p[:, :, 1:-1], p[:, :, 2:]], 0).transpose(3, 0, 1, 2).astype(np.float32)


def build_unet():
    from monai.networks.nets import UNet

    return UNet(spatial_dims=2, in_channels=3, out_channels=1, channels=(16, 32, 64, 128), strides=(2, 2, 2),
                num_res_units=1, dropout=0.1)


class SegmentationStrategy(ABC):
    name = "base"

    def __init__(self) -> None:
        self.pre = Pipeline()

    @abstractmethod
    def predict_proba(self, vol: Volume) -> np.ndarray: ...

    def segment(self, vol: Volume, threshold: float = 0.5) -> np.ndarray:
        x, y = vol.data.shape[:2]
        p = self.predict_proba(vol)[:x, :y]
        m = (p >= threshold) & brain_mask(vol.data)
        return remove_small(m)


class ThresholdStrategy(SegmentationStrategy):
    name = "threshold"

    def __init__(self, z: float = 1.6) -> None:
        super().__init__()
        self.z = z

    def predict_proba(self, vol):
        n = self.pre(vol).data
        return (n > self.z).astype(np.float32)


class UNetStrategy(SegmentationStrategy):
    name = "unet"

    def __init__(self, path: str | Path | None = None) -> None:
        super().__init__()
        import torch

        torch.set_num_threads(int(os.getenv("TORCH_THREADS", 2)))
        self.torch = torch
        self.net = build_unet()
        self.net.load_state_dict(torch.load(path or MODELS / "unet_tumor.pt", map_location="cpu"))
        self.net.eval()

    def predict_proba(self, vol):
        n = self.pre(vol).data
        with self.torch.no_grad():
            out = []
            batch = stack25d(n)
            for i in range(0, len(batch), 16):
                out.append(self.torch.sigmoid(self.net(self.torch.from_numpy(batch[i:i + 16]))).numpy()[:, 0])
        return np.concatenate(out).transpose(1, 2, 0)  # [Z, X, Y] → [X, Y, Z]


def make_strategy(name: str | None = None) -> SegmentationStrategy:
    name = name or os.getenv("SEG_MODEL", "unet")
    if name == "unet" and (MODELS / "unet_tumor.pt").exists():
        return UNetStrategy()
    return ThresholdStrategy()
