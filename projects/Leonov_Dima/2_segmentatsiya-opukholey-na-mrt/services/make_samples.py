"""Создаёт примеры исследований для демо: NIfTI и DICOM-серия (zip). python -m services.make_samples samples/"""
import sys
from pathlib import Path

from tumorseg.io import write_dicom_series
from tumorseg.synth import SPACING, make_case, save_nifti

out = Path(sys.argv[1] if len(sys.argv) > 1 else "samples")
out.mkdir(exist_ok=True)
for i, seed in enumerate([7001, 7002, 7003]):
    v, m = make_case(seed, tumor=i < 2)
    save_nifti(out / f"case_{i + 1}.nii.gz", v)
v, _ = make_case(7004)
write_dicom_series(v, SPACING, out / "case_4_dicom.zip")
print("samples in", out)
