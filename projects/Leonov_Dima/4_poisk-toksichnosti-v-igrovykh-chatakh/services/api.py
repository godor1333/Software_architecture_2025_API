"""chatguard-api: модерация сообщений игрового чата.

POST /v1/messages              — сообщение в Kafka chat.messages (асинхронно, как это делает игровой сервер)
POST /v1/moderate              — синхронная проверка (вердикт, вероятности, действия)
GET  /v1/actions               — журнал модерации (?player_id=, ?status=open — очередь модераторов)
POST /v1/actions/{id}/revert   — отмена действия по апелляции (Command.undo)
GET  /v1/players/{id}          — состояние игрока: предупреждения, мут
GET  /v1/search                — поиск сообщений (Elasticsearch): ?q=, ?player_id=, ?verdict=
GET  /v1/stats
"""
from __future__ import annotations

import os
import time
import uuid
from functools import lru_cache

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from chatguard.classifiers import make_strategy
from chatguard.commands import PlayerStore, RedisPlayerStore
from chatguard.kafka_io import make_producer
from chatguard.service import ModerationService
from chatguard.storage import make_index, make_repo

app = FastAPI(title="ChatGuard — токсичность в игровых чатах", version="1.0")


class ChatMessage(BaseModel):
    message_id: str | None = None
    player_id: str = Field(examples=["P0042"])
    channel_id: str = Field(default="global", examples=["match-17"])
    text: str = Field(min_length=1, max_length=1000, examples=["ты нуб, удали игру"])


def make_players() -> PlayerStore:
    url = os.getenv("REDIS_URL")
    return RedisPlayerStore(url) if url else PlayerStore()


@lru_cache
def deps():
    repo, idx, producer = make_repo(), make_index(), make_producer()
    svc = ModerationService(make_players(), make_strategy())
    svc.subscribe(lambda m, r: [repo.save_action(a, m, r["scores"]) for a in r["actions"]])
    svc.subscribe(lambda m, r: idx.index(m, r["verdict"], r["scores"]))
    return {"svc": svc, "repo": repo, "index": idx, "producer": producer}


def auth(x_api_token: str | None = Header(default=None)):
    if x_api_token != os.getenv("API_TOKEN", "dev-token"):
        raise HTTPException(401, "invalid token")


@app.get("/health")
def health():
    return {"status": "ok", "model": deps()["svc"].model.name}


@app.post("/v1/messages", status_code=202, dependencies=[Depends(auth)])
def submit(m: ChatMessage):
    d = m.model_dump()
    d["message_id"] = d["message_id"] or uuid.uuid4().hex[:16]
    deps()["producer"].send("chat.messages", d, key=d["channel_id"])  # порядок сообщений внутри канала сохраняется
    return {"message_id": d["message_id"], "status": "queued"}


@app.post("/v1/moderate", dependencies=[Depends(auth)])
def moderate(m: ChatMessage):
    d = m.model_dump()
    d["message_id"] = d["message_id"] or uuid.uuid4().hex[:16]
    return deps()["svc"].moderate(d)


@app.get("/v1/actions", dependencies=[Depends(auth)])
def actions(player_id: str | None = None, status: str | None = None, limit: int = 50):
    return deps()["repo"].actions(player_id, status, min(limit, 500))


@app.post("/v1/actions/{action_id}/revert", dependencies=[Depends(auth)])
def revert(action_id: str, moderator: str = "moderator"):
    d = deps()
    rec = d["repo"].get(action_id)
    if not rec:
        raise HTTPException(404, "action not found")
    if rec["status"] == "reverted":
        raise HTTPException(409, "already reverted")
    res = d["svc"].undo(action_id, rec)
    d["repo"].revert(action_id, moderator)
    return {**res, "status": "reverted"}


@app.get("/v1/players/{player_id}", dependencies=[Depends(auth)])
def player(player_id: str):
    st = deps()["svc"].players.get(player_id)
    return {"player_id": player_id, "strikes": st.strikes, "muted": st.muted_until > time.time(),
            "muted_until": st.muted_until or None}


@app.get("/v1/search", dependencies=[Depends(auth)])
def search(q: str = "", player_id: str | None = None, verdict: str | None = None, limit: int = 20):
    return deps()["index"].search(q, player_id, verdict, min(limit, 100))


@app.get("/v1/stats", dependencies=[Depends(auth)])
def stats():
    return deps()["repo"].stats()
