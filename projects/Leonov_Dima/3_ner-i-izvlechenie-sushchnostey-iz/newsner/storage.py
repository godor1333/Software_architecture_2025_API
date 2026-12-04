"""Repository (PostgreSQL) и поисковый индекс (Elasticsearch) за общими интерфейсами + реализации в памяти для тестов."""
from __future__ import annotations

import itertools
import os
import threading
from abc import ABC, abstractmethod
from collections import Counter, defaultdict


class EntityRepository(ABC):
    @abstractmethod
    def save_article(self, art: dict, mentions: list[dict], entities: list[dict]) -> None: ...

    @abstractmethod
    def entity(self, entity_id: str) -> dict | None: ...

    @abstractmethod
    def find_entities(self, q: str = "", type_: str | None = None, limit: int = 20) -> list[dict]: ...


class SearchIndex(ABC):
    @abstractmethod
    def index(self, art: dict, mentions: list[dict]) -> None: ...

    @abstractmethod
    def search(self, q: str = "", entity_id: str | None = None, limit: int = 20) -> list[dict]: ...


class InMemoryRepo(EntityRepository):
    def __init__(self) -> None:
        self.articles: dict[str, dict] = {}
        self.entities: dict[str, dict] = {}
        self.mentions: dict[str, list[dict]] = {}
        self._lock = threading.Lock()

    def save_article(self, art, mentions, entities):
        with self._lock:
            self.articles[art["id"]] = {k: art[k] for k in ("id", "title", "published_at", "source") if k in art}
            for e in entities:
                self.entities.setdefault(e["id"], e)
            self.mentions[art["id"]] = mentions  # перезапись = идемпотентность при повторной доставке

    def _stats(self):
        cnt, arts, co = Counter(), defaultdict(set), defaultdict(Counter)
        for aid, ms in self.mentions.items():
            ids = sorted({m["entity_id"] for m in ms})
            for m in ms:
                cnt[m["entity_id"]] += 1
                arts[m["entity_id"]].add(aid)
            for a, b in itertools.combinations(ids, 2):
                co[a][b] += 1
                co[b][a] += 1
        return cnt, arts, co

    def entity(self, entity_id):
        e = self.entities.get(entity_id)
        if not e:
            return None
        cnt, arts, co = self._stats()
        return {**e, "mentions": cnt[entity_id], "articles": sorted(arts[entity_id])[:50],
                "related": [{"entity_id": k, "name": self.entities[k]["name"], "articles_together": v}
                            for k, v in co[entity_id].most_common(10)]}

    def find_entities(self, q="", type_=None, limit=20):
        cnt, _, _ = self._stats()
        res = [{**e, "mentions": cnt[e["id"]]} for e in self.entities.values()
               if (not type_ or e["type"] == type_) and q.lower() in e["name"].lower()]
        return sorted(res, key=lambda x: -x["mentions"])[:limit]


class PgRepo(EntityRepository):
    def __init__(self, dsn: str) -> None:
        from psycopg_pool import ConnectionPool

        self.pool = ConnectionPool(dsn, min_size=1, max_size=int(os.getenv("DB_POOL_SIZE", 5)), kwargs={"autocommit": True},
                                   open=True, timeout=30)

    def save_article(self, art, mentions, entities):
        ids = sorted({m["entity_id"] for m in mentions})
        with self.pool.connection() as c, c.transaction():
            c.execute("INSERT INTO articles(id, title, source, published_at) VALUES (%s,%s,%s,%s) "
                      "ON CONFLICT (id) DO UPDATE SET title=EXCLUDED.title",
                      (art["id"], art.get("title"), art.get("source"), art.get("published_at")))
            with c.cursor() as cur:
                cur.executemany("INSERT INTO entities(id, type, name) VALUES (%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                                [(e["id"], e["type"], e["name"]) for e in entities])
                c.execute("DELETE FROM mentions WHERE article_id=%s", (art["id"],))  # идемпотентная перезапись
                cur.executemany("INSERT INTO mentions(article_id, entity_id, start_pos, end_pos, surface, source, score) "
                                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                                [(art["id"], m["entity_id"], m["start"], m["end"], m["text"], m["source"], m["score"]) for m in mentions])
                c.execute("DELETE FROM cooccurrence WHERE article_id=%s", (art["id"],))
                cur.executemany("INSERT INTO cooccurrence(article_id, entity_a, entity_b) VALUES (%s,%s,%s)",
                                [(art["id"], a, b) for a, b in itertools.combinations(ids, 2)])

    def entity(self, entity_id):
        with self.pool.connection() as c:
            e = c.execute("SELECT id, type, name FROM entities WHERE id=%s", (entity_id,)).fetchone()
            if not e:
                return None
            n = c.execute("SELECT count(*) FROM mentions WHERE entity_id=%s", (entity_id,)).fetchone()[0]
            arts = [r[0] for r in c.execute("SELECT DISTINCT article_id FROM mentions WHERE entity_id=%s LIMIT 50", (entity_id,))]
            rel = c.execute("""SELECT o.other, e.name, count(*) FROM (
                                 SELECT entity_b AS other FROM cooccurrence WHERE entity_a=%s
                                 UNION ALL SELECT entity_a FROM cooccurrence WHERE entity_b=%s) o
                               JOIN entities e ON e.id=o.other GROUP BY o.other, e.name ORDER BY 3 DESC LIMIT 10""",
                            (entity_id, entity_id)).fetchall()
        return {"id": e[0], "type": e[1], "name": e[2], "mentions": n, "articles": arts,
                "related": [{"entity_id": a, "name": b, "articles_together": k} for a, b, k in rel]}

    def find_entities(self, q="", type_=None, limit=20):
        with self.pool.connection() as c:
            rows = c.execute("""SELECT e.id, e.type, e.name, count(m.*) FROM entities e LEFT JOIN mentions m ON m.entity_id=e.id
                                WHERE (%s::text IS NULL OR e.type=%s) AND e.name ILIKE %s
                                GROUP BY e.id ORDER BY 4 DESC LIMIT %s""", (type_, type_, f"%{q}%", limit)).fetchall()
        return [{"id": a, "type": t, "name": n, "mentions": k} for a, t, n, k in rows]


class InMemoryIndex(SearchIndex):
    def __init__(self) -> None:
        self.docs: dict[str, dict] = {}

    def index(self, art, mentions):
        self.docs[art["id"]] = {"id": art["id"], "title": art.get("title"), "text": art["text"],
                                "entities": sorted({m["entity_id"] for m in mentions})}

    def search(self, q="", entity_id=None, limit=20):
        words = q.lower().split()
        hits = [d for d in self.docs.values() if (not entity_id or entity_id in d["entities"])
                and all(w in d["text"].lower() for w in words)]
        return [{"id": d["id"], "title": d["title"], "entities": d["entities"]} for d in hits[:limit]]


class ElasticIndex(SearchIndex):
    INDEX = "news"
    MAPPING = {"settings": {"analysis": {"analyzer": {"ru": {"type": "russian"}}}},
               "mappings": {"properties": {"title": {"type": "text", "analyzer": "russian"},
                                           "text": {"type": "text", "analyzer": "russian"},
                                           "entities": {"type": "keyword"}, "entity_names": {"type": "text"},
                                           "published_at": {"type": "date"}}}}

    def __init__(self, url: str) -> None:
        import time

        from elasticsearch import Elasticsearch

        self.es = Elasticsearch(url, request_timeout=30)
        for attempt in range(60):
            try:
                if not self.es.indices.exists(index=self.INDEX):
                    self.es.indices.create(index=self.INDEX, **self.MAPPING)
                break
            except Exception:
                if attempt == 59:
                    raise
                time.sleep(2)

    def index(self, art, mentions):
        self.es.index(index=self.INDEX, id=art["id"], document={
            "title": art.get("title"), "text": art["text"], "published_at": art.get("published_at"),
            "entities": sorted({m["entity_id"] for m in mentions}), "entity_names": sorted({m["text"] for m in mentions})})

    def search(self, q="", entity_id=None, limit=20):
        must = [{"multi_match": {"query": q, "fields": ["title^2", "text", "entity_names"]}}] if q else []
        flt = [{"term": {"entities": entity_id}}] if entity_id else []
        r = self.es.search(index=self.INDEX, size=limit, query={"bool": {"must": must or [{"match_all": {}}], "filter": flt}})
        return [{"id": h["_id"], "title": h["_source"]["title"], "entities": h["_source"]["entities"], "score": h["_score"]}
                for h in r["hits"]["hits"]]


_REPO, _INDEX = InMemoryRepo(), InMemoryIndex()


def make_repo() -> EntityRepository:
    dsn = os.getenv("DATABASE_URL")
    return PgRepo(dsn) if dsn else _REPO


def make_index() -> SearchIndex:
    url = os.getenv("ELASTIC_URL")
    return ElasticIndex(url) if url else _INDEX
