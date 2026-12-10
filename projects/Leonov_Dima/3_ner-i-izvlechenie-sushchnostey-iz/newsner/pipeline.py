"""Конвейер обработки статьи + Observer для побочных действий после обработки.

ArticlePipeline.process: очистка текста → NER (Strategy) → entity linking → событие ArticleProcessed.
Подписчики (Observer) получают событие независимо друг от друга: запись в PostgreSQL, индексация в Elasticsearch,
детектор «всплесков» упоминаний. Добавление нового действия не требует менять конвейер.
"""
from __future__ import annotations

import html
import re
import time
from collections import Counter, deque
from typing import Protocol

from .linking import EntityLinker
from .ner import NerStrategy
from .storage import EntityRepository, SearchIndex

TAG = re.compile(r"<[^>]+>")
WS = re.compile(r"\s+")


def clean(text: str) -> str:
    return WS.sub(" ", html.unescape(TAG.sub(" ", text))).strip()


class Subscriber(Protocol):
    def on_processed(self, art: dict, mentions: list[dict], entities: list[dict]) -> None: ...


class ArticlePipeline:
    def __init__(self, ner: NerStrategy, linker: EntityLinker) -> None:
        self.ner, self.linker = ner, linker
        self.subscribers: list[Subscriber] = []

    def subscribe(self, s: Subscriber) -> "ArticlePipeline":
        self.subscribers.append(s)
        return self

    def process(self, art: dict) -> dict:
        t0 = time.perf_counter()
        art = {**art, "text": clean(art["text"])}
        art.setdefault("title", art["text"][:80])
        ms = self.linker.link_document(self.ner.extract(art["text"]))
        mentions = [m.as_dict() for m in ms]
        entities, seen = [], set()
        for m in ms:
            if m.entity_id not in seen:
                seen.add(m.entity_id)
                kb = self.linker.kb.get(m.entity_id) or self.linker.new_entities.get(m.entity_id)
                entities.append({"id": m.entity_id, "type": m.type, "name": kb["name"] if kb else m.text,
                                 "is_new": m.entity_id not in self.linker.kb})
        for s in self.subscribers:
            s.on_processed(art, mentions, entities)
        return {"id": art["id"], "title": art["title"], "mentions": mentions, "entities": entities,
                "ner": self.ner.name, "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}


class RepoWriter:
    def __init__(self, repo: EntityRepository) -> None:
        self.repo = repo

    def on_processed(self, art, mentions, entities):
        self.repo.save_article(art, mentions, entities)


class SearchIndexer:
    def __init__(self, index: SearchIndex) -> None:
        self.idx = index

    def on_processed(self, art, mentions, entities):
        self.idx.index(art, mentions)


class TrendDetector:
    """Сущность упомянута в ≥ threshold из последних window статей → событие в топик entities.trending."""

    def __init__(self, producer=None, window: int = 200, threshold: int = 30) -> None:
        self.producer, self.window, self.threshold = producer, deque(maxlen=window), threshold
        self.fired: set[str] = set()

    def on_processed(self, art, mentions, entities):
        self.window.append({e["id"] for e in entities})
        cnt = Counter(i for ids in self.window for i in ids)
        for eid, n in cnt.items():
            if n >= self.threshold and eid not in self.fired:
                self.fired.add(eid)
                if self.producer:
                    self.producer.send("entities.trending", {"entity_id": eid, "articles": n, "window": len(self.window)}, key=eid)
