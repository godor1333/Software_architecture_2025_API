"""payguard-api: синхронный скоринг для платёжного шлюза и асинхронный приём транзакций в Kafka.

POST /v1/score                — скоринг транзакции «в линию» (решение до авторизации платежа)
POST /v1/transactions         — асинхронно: транзакция публикуется в Kafka transactions.incoming
GET  /v1/transactions/{tx_id} — решение по транзакции из аналитического хранилища (ClickHouse)
GET  /v1/stats                — сводка решений
GET  /health
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from payguard.kafka_io import make_producer
from payguard.service import ScoringService
from payguard.storage import make_feature_store, make_sink
from payguard.strategies import make_strategy

app = FastAPI(title="PayGuard — антифрод платежей", version="1.0")
TOPIC_IN = "transactions.incoming"


class Tx(BaseModel):
    tx_id: str = Field(examples=["a1b2c3d4e5f60718"])
    user_id: str = Field(examples=["U00042"])
    ts: str = Field(examples=["2026-11-01T02:14:00"])
    amount: float = Field(gt=0, examples=[48990.0])
    currency: str = "RUB"
    merchant_category: str = Field(examples=["electronics"])
    payment_method: Literal["card", "sbp", "wallet"] = "card"
    device_id: str = Field(examples=["X771203"])
    ip: str = Field(examples=["185.12.4.9"])
    ip_country: str = Field(min_length=2, max_length=2, examples=["NG"])
    billing_country: str = Field(min_length=2, max_length=2, examples=["RU"])


@lru_cache
def deps():
    return {"svc": ScoringService(make_feature_store(), make_strategy(), float(os.getenv("BLOCK_THRESHOLD", 0.85)),
                                  float(os.getenv("REVIEW_THRESHOLD", 0.5))),
            "sink": make_sink(), "producer": make_producer()}


def auth(x_api_token: str | None = Header(default=None)):
    if x_api_token != os.getenv("API_TOKEN", "dev-token"):
        raise HTTPException(401, "invalid token")


@app.get("/health")
def health():
    d = deps()
    br = d["svc"].chain
    while br and not hasattr(br, "breaker"):
        br = br._next
    return {"status": "ok", "model": d["svc"].strategy.name, "model_breaker": br.breaker.state if br else None}


@app.post("/v1/score", dependencies=[Depends(auth)])
def score(tx: Tx):
    d = deps()
    res = d["svc"].score(tx.model_dump())
    d["sink"].write([res])
    if res["decision"] != "approve":
        d["producer"].send("fraud.alerts", res, key=tx.user_id)
    return res


@app.post("/v1/transactions", status_code=202, dependencies=[Depends(auth)])
def submit(tx: Tx):
    deps()["producer"].send(TOPIC_IN, tx.model_dump(), key=tx.user_id)  # key=user_id: события клиента — в одной партиции
    return {"tx_id": tx.tx_id, "status": "queued", "topic": TOPIC_IN}


@app.get("/v1/transactions/{tx_id}", dependencies=[Depends(auth)])
def get_tx(tx_id: str):
    r = deps()["sink"].get(tx_id)
    if not r:
        raise HTTPException(404, "not scored yet")
    return r


@app.get("/v1/stats", dependencies=[Depends(auth)])
def stats():
    return deps()["sink"].stats()
