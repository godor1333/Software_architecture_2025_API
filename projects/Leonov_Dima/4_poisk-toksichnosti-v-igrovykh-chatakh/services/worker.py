"""Kafka-воркер модерации: chat.messages → цепочка проверок → moderation.events (+ chat.delivered для чистых).

Ключ сообщений — channel_id: сообщения одного матча обрабатываются по порядку одним consumer'ом (важно для флуд-контроля).
Подписчики (Observer): журнал PostgreSQL, индекс Elasticsearch, публикация событий в Kafka.
"""
from __future__ import annotations

import logging

from chatguard.classifiers import make_strategy
from chatguard.kafka_io import make_consumer, make_producer, run_consumer_loop
from chatguard.service import ModerationService
from chatguard.storage import make_index, make_repo
from services.api import make_players

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def build(producer, repo, index, players=None) -> ModerationService:
    svc = ModerationService(players or make_players(), make_strategy())
    svc.subscribe(lambda m, r: [repo.save_action(a, m, r["scores"]) for a in r["actions"]])
    svc.subscribe(lambda m, r: index.index(m, r["verdict"], r["scores"]))
    svc.subscribe(lambda m, r: producer.send("moderation.events", r, key=r["player_id"]) if r["verdict"] != "clean" else None)
    svc.subscribe(lambda m, r: producer.send("chat.delivered", m, key=m.get("channel_id")) if r["deliver"] else None)
    return svc


class Handler:
    def __init__(self, svc: ModerationService) -> None:
        self.svc = svc

    def __call__(self, msg):
        self.svc.moderate(msg.json())


if __name__ == "__main__":
    producer = make_producer()
    svc = build(producer, make_repo(), make_index())
    run_consumer_loop(make_consumer("chat.messages", group_id="moderation"), Handler(svc), producer=producer,
                      dlq_topic="chat.messages.dlq")
