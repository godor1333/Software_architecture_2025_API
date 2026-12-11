"""tumorseg-api: приём МРТ-исследований, статус, маска, объём опухоли и визуализация.

POST /v1/studies              — загрузка .nii/.nii.gz или .zip с DICOM-серией (multipart); ?sync=true — сразу сегментировать
GET  /v1/studies              — последние исследования
GET  /v1/studies/{id}         — статус и объём опухоли (мл)
GET  /v1/studies/{id}/mask    — маска NIfTI (.nii.gz)
GET  /v1/studies/{id}/preview — PNG-срез с наложенной маской (?slice=N)
"""
from __future__ import annotations

import os
from functools import lru_cache

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response

from tumorseg.facade import TumorSegFacade
from tumorseg.models import make_strategy
from tumorseg.storage import make_repo, make_storage

app = FastAPI(title="TumorSeg — сегментация опухолей на МРТ", version="1.0")


@lru_cache
def facade() -> TumorSegFacade:
    repo = make_repo()
    return TumorSegFacade(make_storage(), repo, repo, make_strategy())


def auth(x_api_token: str | None = Header(default=None)):
    if x_api_token != os.getenv("API_TOKEN", "dev-token"):
        raise HTTPException(401, "invalid token")


@app.get("/health")
def health():
    return {"status": "ok", "model": facade().model.name}


@app.post("/v1/studies", status_code=202, dependencies=[Depends(auth)])
async def upload(file: UploadFile = File(...), patient_ref: str | None = Form(None), sync: bool = False):
    try:
        return facade().submit(file.filename or "upload", await file.read(), patient_ref, sync=sync)
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/v1/studies", dependencies=[Depends(auth)])
def list_studies(limit: int = 50):
    return facade().repo.list(min(limit, 500))


def _get(sid):
    s = facade().repo.get(sid)
    if not s:
        raise HTTPException(404, "study not found")
    return s


@app.get("/v1/studies/{sid}", dependencies=[Depends(auth)])
def get_study(sid: str):
    return _get(sid)


@app.get("/v1/studies/{sid}/mask", dependencies=[Depends(auth)])
def get_mask(sid: str):
    if _get(sid)["status"] != "done":
        raise HTTPException(409, "not processed yet")
    return Response(facade().storage.get(f"masks/{sid}.nii.gz"), media_type="application/gzip",
                    headers={"Content-Disposition": f'attachment; filename="{sid}_mask.nii.gz"'})


@app.get("/v1/studies/{sid}/preview", dependencies=[Depends(auth)])
def preview(sid: str, slice: int | None = None):  # noqa: A002
    if _get(sid)["status"] != "done":
        raise HTTPException(409, "not processed yet")
    try:
        return Response(facade().preview(sid, slice), media_type="image/png")
    except ValueError as e:
        raise HTTPException(422, str(e))
