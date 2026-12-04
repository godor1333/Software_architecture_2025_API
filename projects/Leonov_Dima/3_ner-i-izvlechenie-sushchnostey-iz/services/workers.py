"""Kafka-воркеры.

ner     : news.raw → очистка, NER, связывание → news.entities (группа ner-extractor, масштабируется репликами)
indexer : news.entities → Observer-подписчики: PostgreSQL (сущности, упоминания, совместная встречаемость),
          Elasticsearch (поиск), детектор трендов → entities.trending (группа entity-indexer)
Запуск: python -m services.workers ner | indexer
"""
from __future__ import annotations

import logging
import sys

from newsner.kafka_io import make_consumer, make_producer, run_consumer_loop
from newsner.linking import EntityLinker
from newsner.ner import make_strategy
from newsner.pipeline import ArticlePipeline, RepoWriter, SearchIndexer, TrendDetector
from newsner.storage import make_index, make_repo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


class NerHandler:
    def __init__(self, pipe: ArticlePipeline, producer) -> None:
        self.pipe, self.producer = pipe, producer

    def __call__(self, msg):
        art = msg.json()
        res = self.pipe.process(art)
        self.producer.send("news.entities", {"article": {**art, "title": res["title"]}, "mentions": res["mentions"],
                                             "entities": res["entities"]}, key=art["id"])


class IndexHandler:
    def __init__(self, subscribers) -> None:
        self.subs = subscribers

    def __call__(self, msg):
        d = msg.json()
        for s in self.subs:
            s.on_processed(d["article"], d["mentions"], d["entities"])


def main(role: str) -> None:
    producer = make_producer()
    if role == "ner":
        consumer, handler = make_consumer("news.raw", group_id="ner-extractor"), NerHandler(
            ArticlePipeline(make_strategy(), EntityLinker()), producer)
        dlq = "news.raw.dlq"
    elif role == "indexer":
        consumer = make_consumer("news.entities", group_id="entity-indexer")
        handler = IndexHandler([RepoWriter(make_repo()), SearchIndexer(make_index()), TrendDetector(producer)])
        dlq = "news.entities.dlq"
    else:
        raise SystemExit(role)
    run_consumer_loop(consumer, handler, producer=producer, dlq_topic=dlq)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "ner")
