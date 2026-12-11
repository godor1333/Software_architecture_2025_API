"""Facade: единая точка входа для API и воркера — приём исследования, сегментация, результаты.

Внутри: Adapter (чтение NIfTI/DICOM) → Pipeline (предобработка) → Strategy (модель) → Repository/S3 (сохранение).
"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

import numpy as np

from .io import Volume, read_volume, to_nifti_bytes
from .models import SegmentationStrategy
from .storage import JobQueue, ObjectStorage, StudyRepository
from .viz import overlay_png

MAX_BYTES = 300 * 1024 * 1024


class TumorSegFacade:
    def __init__(self, storage: ObjectStorage, repo: StudyRepository, queue: JobQueue, model: SegmentationStrategy) -> None:
        self.storage, self.repo, self.queue, self.model = storage, repo, queue, model

    def submit(self, filename: str, data: bytes, patient_ref: str | None = None, sync: bool = False) -> dict:
        if len(data) > MAX_BYTES:
            raise ValueError("file is too large")
        vol = read_volume(filename, data)  # валидация формата сразу, до постановки в очередь
        if vol.data.ndim != 3 or min(vol.data.shape) < 8:
            raise ValueError(f"unexpected volume shape {vol.data.shape}")
        sid = uuid.uuid4().hex[:12]
        self.storage.put(f"raw/{sid}.nii.gz", to_nifti_bytes(vol.data, vol.spacing), "application/gzip")
        self.repo.create({"study_id": sid, "patient_ref": patient_ref, "filename": filename, "status": "queued",
                          "shape": list(vol.data.shape), "spacing": list(vol.spacing)})
        if sync:
            return self.process(sid, vol)
        self.queue.push(sid)
        return self.repo.get(sid)

    def process(self, sid: str, vol: Volume | None = None) -> dict:
        t0 = time.perf_counter()
        if vol is None:
            vol = read_volume("x.nii.gz", self.storage.get(f"raw/{sid}.nii.gz"))
        mask = self.model.segment(vol)
        voxels = int(mask.sum())
        self.storage.put(f"masks/{sid}.nii.gz", to_nifti_bytes(mask.astype(np.uint8), vol.spacing), "application/gzip")
        self.storage.put(f"previews/{sid}.png", overlay_png(vol.data, mask), "image/png")
        self.repo.update(sid, status="done", model=self.model.name, tumor_voxels=voxels,
                         tumor_volume_ml=round(voxels * vol.voxel_ml, 2),
                         max_slice=int(np.argmax(mask.sum((0, 1)))) if voxels else None,
                         processed_at=datetime.now(timezone.utc), processing_ms=int((time.perf_counter() - t0) * 1000))
        return self.repo.get(sid)

    def fail(self, sid: str, err: str) -> None:
        self.repo.update(sid, status="failed", error=err[:500])

    def preview(self, sid: str, z: int | None = None) -> bytes:
        if z is None:
            return self.storage.get(f"previews/{sid}.png")
        vol = read_volume("x.nii.gz", self.storage.get(f"raw/{sid}.nii.gz"))
        mask = read_volume("m.nii.gz", self.storage.get(f"masks/{sid}.nii.gz")).data
        if not 0 <= z < vol.data.shape[2]:
            raise ValueError("slice out of range")
        return overlay_png(vol.data, mask, z)
