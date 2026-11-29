from fastapi.testclient import TestClient
from api.main import app
from models import RawPaperInput
from nlp.deduplicator import PaperDeduplicator

client = TestClient(app)


def test_health_endpoint():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"


def test_exact_and_near_deduplication():
    dedup = PaperDeduplicator(similarity_threshold=0.75)
    p1 = RawPaperInput(
        paper_id="orig-1",
        title="Attention Is All You Need in Distributed Systems",
        abstract="We propose a novel transformer architecture for microservice trace analysis achieving state of the art F1.",
        full_text="Full text details.",
    )
    p2_dup = RawPaperInput(
        paper_id="dup-1",
        title="Attention Is All You Need in Distributed Systems!",
        abstract="We propose a novel transformer architecture for microservice trace analysis achieving state of the art F1.",
        full_text="Reprint.",
    )
    _, d1 = dedup.check_and_register(p1)
    _, d2 = dedup.check_and_register(p2_dup)
    assert d1 is None
    assert d2 == "orig-1"


def test_ingest_batch_producer_consumer_and_dlq():
    payload = {
        "papers": [
            {
                "paper_id": "p-batch-1",
                "source": "arXiv",
                "external_id": "2501.10001",
                "title": "Deep Reinforcement Learning for Warehouse AGVs",
                "authors": ["L. Tyutereva"],
                "category": "cs.RO",
                "abstract": "Warehouse routing problem is challenging under dynamic obstacles. We propose PPO routing algorithm.",
                "full_text": (
                    "Autonomous navigation in crowded aisles is a hard problem. "
                    "We propose a Proximal Policy Optimization method with safety penalties. "
                    "Our experiments achieve 97% delivery success rate and reduce travel time by 35%. "
                    "A limitation is retraining cost for new rack layouts."
                ),
            },
            {
                "paper_id": "p-batch-1-dup",
                "source": "PubMed",
                "external_id": "PM-99",
                "title": "Deep Reinforcement Learning for Warehouse AGVs",
                "authors": ["L. Tyutereva"],
                "category": "cs.RO",
                "abstract": "Warehouse routing problem is challenging under dynamic obstacles. We propose PPO routing algorithm.",
                "full_text": "Duplicate text.",
            },
            {
                "paper_id": "p-bad-dlq",
                "source": "arXiv",
                "title": "",
                "abstract": "",
                "full_text": "",
            },
        ]
    }
    resp = client.post("/api/v1/papers/batch", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_received"] == 3
    assert body["unique_summarized"] == 1
    assert body["duplicates_filtered"] == 1
    assert body["failed_to_dlq"] == 1


def test_structured_annotation_and_search():
    resp = client.post(
        "/api/v1/papers/ingest",
        json={
            "paper_id": "p-search-1",
            "title": "Kafka Event Sourcing Patterns",
            "category": "cs.DC",
            "abstract": "Event sourcing suffers from schema drift. We propose Avro contracts and idempotent consumers.",
            "full_text": "We propose an Avro schema registry method. Experiments achieve zero data loss across 10k events. High storage overhead is a limitation.",
        },
    )
    assert resp.status_code == 200
    ann = resp.json()["annotation"]
    assert ann is not None
    assert len(ann["tldr"]) > 10
    assert 0.0 < ann["compression_ratio"] <= 1.5

    search = client.get("/api/v1/papers/search?q=Kafka")
    assert search.status_code == 200
    assert len(search.json()) >= 1


def test_harvest_and_strategy_switch():
    sw = client.post("/api/v1/strategy?mode=lead_baseline")
    assert sw.status_code == 200
    hv = client.post("/api/v1/papers/harvest?query=graph&limit=2")
    assert hv.status_code == 200
    assert len(hv.json()) == 2
    analytics = client.get("/api/v1/analytics")
    assert analytics.status_code == 200
    assert analytics.json()["unique_papers"] >= 1
