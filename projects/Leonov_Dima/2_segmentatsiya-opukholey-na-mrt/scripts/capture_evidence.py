"""Capture real local HTTP inference from the saved MONAI U-Net.

Run from the project directory after installing torch and requirements.txt:
    python scripts/capture_evidence.py
Optional real Swagger screenshots (Node + Playwright + Chromium/Edge):
    python scripts/capture_evidence.py --node node --browser PATH_TO_BROWSER
    # Set NODE_PATH if Playwright is installed outside this project.

The service uses a temporary local object store and in-memory study metadata.
This verifies the synchronous API path; it does not verify Docker/PostgreSQL/S3.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx
import nibabel as nib
import numpy as np

from tumorseg.synth import SHAPE, SPACING, make_case, save_nifti
from tumorseg.train import dice, iou


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18202)
    parser.add_argument("--seed", type=int, default=7001)
    parser.add_argument("--node", help="Node executable; enables actual browser screenshots")
    parser.add_argument("--browser", help="Chromium/Edge executable for Playwright")
    parser.add_argument("--playwright-module", help="Absolute path to Playwright package if needed")
    args = parser.parse_args()
    evidence = ROOT / "docs" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "img").mkdir(parents=True, exist_ok=True)
    source = evidence / "input_seed_7001.nii.gz"
    truth = evidence / "ground_truth_seed_7001.nii.gz"
    patient_ref = f"SYNTHETIC-DEMO-{args.seed}"
    if args.seed != 7001:
        source = evidence / f"input_seed_{args.seed}.nii.gz"
        truth = evidence / f"ground_truth_seed_{args.seed}.nii.gz"
    volume, truth_array = make_case(args.seed, tumor=True)
    save_nifti(source, volume)
    save_nifti(truth, truth_array)
    traces = []
    base = f"http://127.0.0.1:{args.port}"
    headers = {"X-API-Token": "dev-token"}
    started = datetime.now(timezone.utc).isoformat()
    packages = ["torch", "monai", "nibabel", "pydicom", "numpy", "scipy", "fastapi", "pydantic", "uvicorn", "httpx", "pytest"]
    manifest = {
        "captured_at_utc": started,
        "mode": "real localhost uvicorn HTTP; synchronous processing; CPU",
        "base_url": base,
        "runtime": {"python": sys.version, "platform": platform.platform(),
                    "packages": {p: importlib.metadata.version(p) for p in packages}},
        "model": {"name": "unet", "path": "models/unet_tumor.pt", "sha256": sha256(ROOT / "models/unet_tumor.pt")},
        "input": {"generator": "tumorseg.synth.make_case", "seed": args.seed, "tumor": True,
                  "shape": list(SHAPE), "spacing_mm": list(SPACING),
                  "file": source.relative_to(ROOT).as_posix(), "sha256": sha256(source),
                  "ground_truth": truth.relative_to(ROOT).as_posix(), "ground_truth_sha256": sha256(truth),
                  "dtype": str(volume.dtype), "synthetic": True},
        "limitations": ["One deterministic synthetic MRI phantom; no real patient data or clinical validation.",
                        "Local object files and in-memory metadata; Docker Compose, PostgreSQL and S3 were not run.",
                        "Synchronous HTTP upload is demonstrated; distributed asynchronous worker deployment is not demonstrated."],
    }

    def request(client, method, path, stem, *, upload=False, binary=False, **kwargs):
        response = client.request(method, path, **kwargs)
        suffix = ".nii.gz" if stem == "predicted_mask" else ".png" if binary else ".json"
        saved = evidence / (stem + suffix)
        if binary:
            saved.write_bytes(response.content)
        else:
            try:
                write_json(saved, response.json())
            except ValueError:
                saved.write_text(response.text, encoding="utf-8")
        traces.append({"method": method, "url": str(response.request.url),
                       "request_headers": {"X-API-Token": "dev-token"} if "headers" in kwargs else {},
                       "request_body": {"file": source.relative_to(ROOT).as_posix(), "sha256": sha256(source),
                                        "patient_ref": patient_ref} if upload else None,
                       "status_code": response.status_code,
                       "response_content_type": response.headers.get("content-type"),
                       "response_file": saved.relative_to(ROOT).as_posix(), "response_sha256": sha256(saved)})
        write_json(evidence / "http_trace.json", traces)
        response.raise_for_status()
        return response

    with tempfile.TemporaryDirectory(prefix="tumorseg-evidence-") as temporary:
        env = os.environ.copy()
        env.update({"LOCAL_STORAGE": temporary, "SEG_MODEL": "unet", "API_TOKEN": "dev-token", "TORCH_THREADS": "2"})
        env.pop("DATABASE_URL", None)
        env.pop("S3_ENDPOINT", None)
        server_cmd = [sys.executable, "-m", "uvicorn", "services.api:app", "--host", "127.0.0.1", "--port", str(args.port)]
        with (evidence / "server.log").open("w", encoding="utf-8") as log:
            server = subprocess.Popen(server_cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                      creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            try:
                with httpx.Client(base_url=base, timeout=120, trust_env=False) as client:
                    deadline = time.monotonic() + 90
                    while True:
                        if server.poll() is not None:
                            raise RuntimeError("uvicorn exited; see docs/evidence/server.log")
                        try:
                            health = client.get("/health")
                            if health.status_code == 200:
                                break
                        except httpx.ConnectError:
                            pass
                        if time.monotonic() >= deadline:
                            raise TimeoutError("uvicorn startup; see docs/evidence/server.log")
                        time.sleep(0.25)
                    health = request(client, "GET", "/health", "health")
                    assert health.json()["model"] == "unet", health.text
                    with source.open("rb") as file:
                        result = request(client, "POST", "/v1/studies?sync=true", "upload_response", upload=True,
                                         files={"file": (source.name, file, "application/gzip")},
                                         data={"patient_ref": patient_ref}, headers=headers)
                    assert result.status_code == 202 and result.json()["status"] == "done", result.text
                    sid = result.json()["study_id"]
                    retrieved = request(client, "GET", f"/v1/studies/{sid}", "study_response", headers=headers)
                    request(client, "GET", f"/v1/studies/{sid}/mask", "predicted_mask", binary=True, headers=headers)
                    preview = request(client, "GET", f"/v1/studies/{sid}/preview", "api_preview", binary=True, headers=headers)
                    (ROOT / "docs/img/service_mask_preview.png").write_bytes(preview.content)
                    pred = np.asarray(nib.load(str(evidence / "predicted_mask.nii.gz")).dataobj).astype(bool)
                    ground_truth = truth_array.astype(bool)
                    assert pred.shape == SHAPE
                    manifest["result"] = retrieved.json()
                    manifest["single_case_metrics"] = {
                        "dice": dice(pred, ground_truth), "iou": iou(pred, ground_truth),
                        "predicted_voxels": int(pred.sum()), "ground_truth_voxels": int(ground_truth.sum()),
                        "predicted_volume_ml": float(pred.sum() * np.prod(SPACING) / 1000),
                        "ground_truth_volume_ml": float(ground_truth.sum() * np.prod(SPACING) / 1000),
                        "volume_abs_error_ml": float(abs(int(pred.sum()) - int(ground_truth.sum())) * np.prod(SPACING) / 1000),
                    }
                    manifest["output_files"] = {p.name: sha256(p) for p in [evidence / "predicted_mask.nii.gz", evidence / "api_preview.png"]}
                    write_json(evidence / "manifest.json", manifest)
                    if args.node:
                        command = [args.node, str(ROOT / "scripts/capture_swagger.cjs"), base, sid, str(ROOT)]
                        if args.browser:
                            command += [args.browser]
                        if args.playwright_module:
                            command += [args.playwright_module]
                        subprocess.run(command, cwd=ROOT, check=True, env=env)
                        manifest["screenshots"] = ["docs/img/service_swagger_result.png", "docs/img/service_swagger_health.png", "docs/img/service_swagger_response_body.png"]
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=10)
    manifest["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
    write_json(evidence / "manifest.json", manifest)
    print(json.dumps({"status": "captured", "study_id": manifest["result"]["study_id"],
                      "metrics": manifest["single_case_metrics"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
