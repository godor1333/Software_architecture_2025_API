"""machinewatch-api.

POST /v1/telemetry                — пакет показаний → Kafka telemetry.raw (ключ machine_id)
POST /v1/predict                  — синхронный прогноз по окну показаний одного станка (≥ 60 точек)
GET  /v1/machines                 — станки, отсортированные по вероятности отказа
GET  /v1/machines/{id}/health     — последний прогноз, признаки, почасовые агрегаты за 24 ч
GET  /v1/alerts                   — тревоги (?status=open, ?machine_id=)
POST /v1/alerts/{id}/ack          — подтверждение тревоги инженером
"""
from __future__ import annotations

import os
from functools import lru_cache

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from machinewatch.kafka_io import make_producer
from machinewatch.models import make_model
from machinewatch.service import PredictorService
from machinewatch.storage import make_repo

app = FastAPI(title="MachineWatch — прогноз поломок оборудования", version="1.0")


class Reading(BaseModel):
    machine_id: str = Field(examples=["M007"])
    ts: float = Field(description="unix-время, с", examples=[1790000000])
    temperature: float = Field(ge=-40, le=200)
    vibration: float = Field(ge=0, le=100)
    load: float = Field(ge=0, le=100)
    rpm: float = Field(ge=0, le=20000)
    current: float = Field(ge=0, le=1000)


class Batch(BaseModel):
    readings: list[Reading] = Field(min_length=1, max_length=10000)


@lru_cache
def deps():
    return {"repo": make_repo(), "producer": make_producer(), "svc": PredictorService(make_model())}


def auth(x_api_token: str | None = Header(default=None)):
    if x_api_token != os.getenv("API_TOKEN", "dev-token"):
        raise HTTPException(401, "invalid token")


@app.get("/health")
def health():
    return {"status": "ok", "model": deps()["svc"].model.name}


@app.post("/v1/telemetry", status_code=202, dependencies=[Depends(auth)])
def telemetry(b: Batch):
    p = deps()["producer"]
    for r in b.readings:
        p.send("telemetry.raw", r.model_dump(), key=r.machine_id)
    return {"accepted": len(b.readings)}


@app.post("/v1/predict", dependencies=[Depends(auth)])
def predict(b: Batch):
    if len({r.machine_id for r in b.readings}) != 1:
        raise HTTPException(422, "readings must belong to one machine")
    try:
        return deps()["svc"].predict_window([r.model_dump() for r in b.readings])
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/v1/machines", dependencies=[Depends(auth)])
def machines():
    return deps()["repo"].machines()


@app.get("/v1/machines/{machine_id}/health", dependencies=[Depends(auth)])
def health_of(machine_id: str):
    h = deps()["repo"].machine_health(machine_id)
    if not h:
        raise HTTPException(404, "no predictions for machine")
    return h


@app.get("/v1/alerts", dependencies=[Depends(auth)])
def alerts(status: str | None = None, machine_id: str | None = None, limit: int = 50):
    return deps()["repo"].alerts(status, machine_id, min(limit, 500))


@app.post("/v1/alerts/{alert_id}/ack", dependencies=[Depends(auth)])
def ack(alert_id: str, user: str = "engineer"):
    if not deps()["repo"].ack_alert(alert_id, user):
        raise HTTPException(409, "alert not found or already acknowledged")
    return {"alert_id": alert_id, "status": "acknowledged"}
