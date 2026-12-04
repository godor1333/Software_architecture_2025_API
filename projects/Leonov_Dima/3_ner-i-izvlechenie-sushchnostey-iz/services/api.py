"""newsner-api: приём статей, синхронное извлечение, поиск по сущностям.

POST /v1/articles          — статья в Kafka news.raw (асинхронная обработка воркерами)
POST /v1/extract           — синхронно: сущности статьи + связывание (без сохранения)
GET  /v1/entities          — поиск сущностей (?q=, ?type=PER|ORG|LOC|EVENT)
GET  /v1/entities/{id}     — карточка сущности: число упоминаний, статьи, связанные сущности
GET  /v1/search            — полнотекстовый поиск статей (Elasticsearch), фильтр ?entity_id=
"""
from __future__ import annotations

import os
import uuid
from functools import lru_cache
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from newsner.kafka_io import make_producer
from newsner.linking import EntityLinker
from newsner.ner import make_strategy
from newsner.pipeline import ArticlePipeline
from newsner.storage import make_index, make_repo

app = FastAPI(title="NewsNER — сущности в новостях", version="1.0")


class Article(BaseModel):
    id: str | None = Field(default=None, examples=["rbc-2026-11-16-0042"])
    title: str | None = None
    text: str = Field(min_length=20, max_length=200_000,
                      examples=["Глава Сбербанка Андрей Корнилов выступил на ПМЭФ в Санкт-Петербурге."])
    source: str | None = Field(default=None, examples=["rss:rbc"])
    published_at: str | None = Field(default=None, examples=["2026-11-16T10:00:00Z"])


@lru_cache
def deps():
    return {"pipe": ArticlePipeline(make_strategy(), EntityLinker()), "repo": make_repo(), "index": make_index(),
            "producer": make_producer()}


def auth(x_api_token: str | None = Header(default=None)):
    if x_api_token != os.getenv("API_TOKEN", "dev-token"):
        raise HTTPException(401, "invalid token")


@app.get("/health")
def health():
    return {"status": "ok", "ner": deps()["pipe"].ner.name}


@app.post("/v1/articles", status_code=202, dependencies=[Depends(auth)])
def submit(a: Article):
    d = a.model_dump()
    d["id"] = d["id"] or uuid.uuid4().hex[:16]
    deps()["producer"].send("news.raw", d, key=d["id"])
    return {"id": d["id"], "status": "queued"}


@app.post("/v1/extract", dependencies=[Depends(auth)])
def extract(a: Article):
    d = a.model_dump()
    d["id"] = d["id"] or "adhoc"
    return deps()["pipe"].process(d)


@app.get("/v1/entities", dependencies=[Depends(auth)])
def entities(q: str = "", type: Literal["PER", "ORG", "LOC", "EVENT"] | None = None, limit: int = 20):  # noqa: A002
    return deps()["repo"].find_entities(q, type, min(limit, 200))


@app.get("/v1/entities/{entity_id}", dependencies=[Depends(auth)])
def entity(entity_id: str):
    e = deps()["repo"].entity(entity_id)
    if not e:
        raise HTTPException(404, "entity not found")
    return e


@app.get("/v1/search", dependencies=[Depends(auth)])
def search(q: str = "", entity_id: str | None = None, limit: int = 20):
    return deps()["index"].search(q, entity_id, min(limit, 100))
