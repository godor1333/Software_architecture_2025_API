"""Adapter: чтение медицинских форматов в единое представление Volume.

NiftiAdapter  — .nii / .nii.gz (nibabel), шаг вокселя из affine;
DicomAdapter  — серия DICOM (zip или каталог .dcm, pydicom): сортировка срезов по ImagePositionPatient,
                RescaleSlope/Intercept, шаг из PixelSpacing и расстояния между срезами.
"""
from __future__ import annotations

import io
import tempfile
import zipfile
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class Volume:
    data: np.ndarray          # [x, y, z], float32
    spacing: tuple[float, float, float]  # мм

    @property
    def voxel_ml(self) -> float:
        return float(np.prod(self.spacing)) / 1000.0


class VolumeAdapter(ABC):
    @abstractmethod
    def can_read(self, filename: str, head: bytes) -> bool: ...

    @abstractmethod
    def read(self, data: bytes) -> Volume: ...


class NiftiAdapter(VolumeAdapter):
    def can_read(self, filename, head):
        return filename.endswith((".nii", ".nii.gz"))

    def read(self, data):
        import nibabel as nib

        suffix = ".nii.gz" if data[:2] == b"\x1f\x8b" else ".nii"
        # nibabel opens the path itself. An open NamedTemporaryFile cannot be
        # reopened on Windows, so close the written file before nib.load.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ("volume" + suffix)
            path.write_bytes(data)
            img = nib.load(str(path))
            vol = np.asarray(img.get_fdata(), dtype=np.float32)
            sp = tuple(float(x) for x in img.header.get_zooms()[:3])
        if vol.ndim == 4:
            vol = vol[..., 0]
        return Volume(vol, sp)


class DicomAdapter(VolumeAdapter):
    def can_read(self, filename, head):
        return filename.endswith(".zip") or head[128:132] == b"DICM"

    def read(self, data):
        import pydicom

        files = []
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                files = [z.read(n) for n in z.namelist() if not n.endswith("/")]
        else:
            files = [data]
        ds = [pydicom.dcmread(io.BytesIO(b)) for b in files]
        ds = [d for d in ds if hasattr(d, "PixelData")]
        if not ds:
            raise ValueError("no DICOM images found")
        ds.sort(key=lambda d: float(d.ImagePositionPatient[2]) if "ImagePositionPatient" in d else float(d.InstanceNumber))
        sl = [d.pixel_array.astype(np.float32) * float(getattr(d, "RescaleSlope", 1)) + float(getattr(d, "RescaleIntercept", 0))
              for d in ds]
        vol = np.stack(sl, axis=-1).transpose(1, 0, 2)  # [row, col, z] → [x, y, z]
        px = [float(x) for x in ds[0].PixelSpacing]
        dz = (abs(float(ds[1].ImagePositionPatient[2]) - float(ds[0].ImagePositionPatient[2]))
              if len(ds) > 1 and "ImagePositionPatient" in ds[0] else float(getattr(ds[0], "SliceThickness", 1)))
        return Volume(vol, (px[1], px[0], dz or 1.0))


ADAPTERS: list[VolumeAdapter] = [NiftiAdapter(), DicomAdapter()]


def read_volume(filename: str, data: bytes) -> Volume:
    for a in ADAPTERS:
        if a.can_read(filename.lower(), data[:132]):
            return a.read(data)
    raise ValueError(f"unsupported format: {filename} (ожидается .nii, .nii.gz или .zip с DICOM)")


def to_nifti_bytes(arr: np.ndarray, spacing) -> bytes:
    import nibabel as nib

    img = nib.Nifti1Image(arr, np.diag(list(spacing) + [1.0]))
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "m.nii.gz"
        nib.save(img, str(p))
        return p.read_bytes()


def write_dicom_series(vol: np.ndarray, spacing, out_zip: Path) -> None:
    """Сохраняет объём как zip-серию DICOM (для тестов и демо DicomAdapter)."""
    import pydicom
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, MRImageStorage, generate_uid

    series = generate_uid()
    with zipfile.ZipFile(out_zip, "w") as z:
        for k in range(vol.shape[2]):
            meta = FileMetaDataset()
            meta.MediaStorageSOPClassUID, meta.MediaStorageSOPInstanceUID = MRImageStorage, generate_uid()
            meta.TransferSyntaxUID = ExplicitVRLittleEndian
            ds = FileDataset(None, {}, file_meta=meta, preamble=b"\0" * 128)
            ds.SOPClassUID, ds.SOPInstanceUID, ds.SeriesInstanceUID = MRImageStorage, meta.MediaStorageSOPInstanceUID, series
            ds.Modality, ds.InstanceNumber = "MR", k + 1
            ds.ImagePositionPatient = [0, 0, k * spacing[2]]
            ds.PixelSpacing, ds.SliceThickness = [spacing[1], spacing[0]], spacing[2]
            sl = vol[:, :, k].T
            ds.Rows, ds.Columns = sl.shape
            ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 16, 16, 15, 0
            ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, "MONOCHROME2"
            ds.RescaleSlope, ds.RescaleIntercept = 1, 0
            ds.PixelData = np.clip(sl, 0, 65535).astype(np.uint16).tobytes()
            buf = io.BytesIO()
            ds.save_as(buf, enforce_file_format=True)
            z.writestr(f"slice_{k:03d}.dcm", buf.getvalue())
