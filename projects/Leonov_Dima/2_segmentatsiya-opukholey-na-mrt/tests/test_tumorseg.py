import gzip
import io
import zipfile

import numpy as np
import pytest

from tumorseg.facade import TumorSegFacade
from tumorseg.io import Volume, read_volume, to_nifti_bytes, write_dicom_series
from tumorseg.models import ThresholdStrategy, make_strategy, remove_small, stack25d
from tumorseg.preprocess import Pipeline, normalize
from tumorseg.storage import InMemoryRepo, LocalStorage
from tumorseg.synth import SPACING, make_case
from tumorseg.train import dice


@pytest.fixture(scope="module")
def case():
    return make_case(123)


def test_synthetic_case_has_tumor_inside_brain(case):
    v, m = case
    assert v.shape == m.shape == (96, 96, 24) and m.sum() > 50 and v[m.astype(bool)].mean() > v[v > 0].mean()


@pytest.mark.parametrize("compressed", [True, False])
def test_nifti_roundtrip_keeps_spacing(case, compressed):
    v, _ = case
    payload = to_nifti_bytes(v, SPACING)
    filename = "a.nii.gz"
    if not compressed:
        payload = gzip.decompress(payload)
        filename = "a.nii"
    vol = read_volume(filename, payload)
    assert vol.spacing == SPACING and np.allclose(vol.data, v)
    assert abs(vol.voxel_ml - 0.003) < 1e-9


def test_dicom_adapter_reads_series(tmp_path, case):
    v, _ = case
    write_dicom_series(v, SPACING, tmp_path / "s.zip")
    vol = read_volume("s.zip", (tmp_path / "s.zip").read_bytes())
    assert vol.data.shape == v.shape and vol.spacing == SPACING
    assert np.allclose(vol.data, np.round(v), atol=1)


def test_unsupported_format():
    with pytest.raises(ValueError):
        read_volume("a.jpg", b"\xff\xd8\xff")


def test_normalization_removes_scanner_scale(case):
    v, _ = case
    a, b = normalize(Volume(v, SPACING)).data, normalize(Volume(v * 3.7, SPACING)).data
    assert np.allclose(a, b, atol=1e-4)


def test_pipeline_pads_to_multiple_of_16():
    vol = Pipeline()(Volume(np.random.rand(90, 70, 10).astype(np.float32) + 1, SPACING))
    assert vol.data.shape[0] % 16 == 0 and vol.data.shape[1] % 16 == 0


def test_stack25d_shape():
    assert stack25d(np.zeros((32, 32, 5), np.float32)).shape == (5, 3, 32, 32)


def test_remove_small_components():
    m = np.zeros((20, 20, 5), np.uint8)
    m[0, 0, 0] = 1
    m[5:10, 5:10, 1:4] = 1
    out = remove_small(m, 10)
    assert out[0, 0, 0] == 0 and out[5:10, 5:10, 1:4].all()


def test_unet_beats_threshold_baseline():
    s = make_strategy("unet")
    if s.name != "unet":
        pytest.skip("модель не обучена")
    d_unet, d_thr = [], []
    for seed in (9100, 9101, 9102):
        v, m = make_case(seed)
        d_unet.append(dice(s.segment(Volume(v, SPACING)).astype(bool), m.astype(bool)))
        d_thr.append(dice(ThresholdStrategy().segment(Volume(v, SPACING)).astype(bool), m.astype(bool)))
    assert np.mean(d_unet) > 0.6 and np.mean(d_unet) > np.mean(d_thr)


def test_facade_queue_worker_flow(tmp_path, case):
    from services.worker import run

    v, m = case
    repo = InMemoryRepo()
    f = TumorSegFacade(LocalStorage(str(tmp_path)), repo, repo, make_strategy())
    st = f.submit("c.nii.gz", to_nifti_bytes(v, SPACING), patient_ref="P-001")
    assert st["status"] == "queued" and repo.q == [st["study_id"]]
    assert run(f, once=True) == 1
    res = repo.get(st["study_id"])
    assert res["status"] == "done" and res["tumor_volume_ml"] > 0
    assert f.preview(st["study_id"])[:4] == b"\x89PNG"
    assert f.preview(st["study_id"], 3)[:4] == b"\x89PNG"
    with pytest.raises(ValueError):
        f.preview(st["study_id"], 99)


def test_worker_marks_failed_study(tmp_path):
    from services.worker import run

    repo = InMemoryRepo()
    f = TumorSegFacade(LocalStorage(str(tmp_path)), repo, repo, ThresholdStrategy())
    repo.create({"study_id": "bad", "filename": "x", "status": "queued"})
    repo.push("bad")  # файла raw/bad.nii.gz нет
    run(f, once=True)
    assert repo.get("bad")["status"] == "failed"


def test_api_upload_sync_and_mask(tmp_path, monkeypatch, case):
    from fastapi.testclient import TestClient

    import services.api as api

    monkeypatch.setenv("LOCAL_STORAGE", str(tmp_path))
    api.facade.cache_clear()
    c = TestClient(api.app)
    h = {"X-API-Token": "dev-token"}
    v, _ = case
    r = c.post("/v1/studies?sync=true", files={"file": ("c.nii.gz", to_nifti_bytes(v, SPACING))}, headers=h)
    assert r.status_code == 202 and r.json()["status"] == "done", r.text
    sid = r.json()["study_id"]
    assert c.get(f"/v1/studies/{sid}/mask", headers=h).content[:2] == b"\x1f\x8b"
    assert c.get(f"/v1/studies/{sid}/preview", headers=h).headers["content-type"] == "image/png"
    assert c.post("/v1/studies", files={"file": ("x.txt", b"hello")}, headers=h).status_code == 422
    assert c.get("/v1/studies/nope", headers=h).status_code == 404
    assert c.get(f"/v1/studies/{sid}").status_code == 401
