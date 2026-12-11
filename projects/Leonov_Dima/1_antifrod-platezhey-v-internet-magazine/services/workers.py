"""Kafka-воркеры (Producer–Consumer).

scorer : transactions.incoming → признаки (Redis) → цепочка правил + модель → transactions.scored, fraud.alerts
sink   : transactions.scored → пакетная запись в ClickHouse (аналитический sink)

Запуск: python -m services.workers scorer | sink
"""
from __future__ import annotations

import logging
import os
import sys

from payguard.kafka_io import make_consumer, make_producer, run_consumer_loop
from payguard.service import ScoringService
from payguard.storage import make_feature_store, make_sink
from payguard.strategies import make_strategy

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("worker")


class ScorerHandler:
    def __init__(self, svc: ScoringService, producer) -> None:
        self.svc, self.producer = svc, producer

    def __call__(self, msg):
        res = self.svc.score(msg.json())
        self.producer.send("transactions.scored", res, key=res["user_id"])
        if res["decision"] != "approve":
            self.producer.send("fraud.alerts", res, key=res["user_id"])


class SinkHandler:
    """Пакетная запись: один INSERT на батч poll() вместо вставки по одной строке."""

    def __init__(self, sink) -> None:
        self.sink = sink

    def handle_batch(self, batch):
        self.sink.write([m.json() for m in batch])

    def __call__(self, msg):
        self.sink.write([msg.json()])


def main(role: str) -> None:
    producer = make_producer()
    if role == "scorer":
        svc = ScoringService(make_feature_store(), make_strategy(), float(os.getenv("BLOCK_THRESHOLD", 0.85)),
                             float(os.getenv("REVIEW_THRESHOLD", 0.5)))
        consumer = make_consumer("transactions.incoming", group_id="tx-scorer")
        handler, dlq = ScorerHandler(svc, producer), "transactions.incoming.dlq"
    elif role == "sink":
        consumer = make_consumer("transactions.scored", group_id="analytics-sink")
        handler, dlq = SinkHandler(make_sink()), "transactions.scored.dlq"
    else:
        raise SystemExit(f"unknown role {role}")
    log.info("worker %s started", role)
    run_consumer_loop(consumer, handler, producer=producer, dlq_topic=dlq)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "scorer")
