import pytest

from newsner.datagen import make_articles
from newsner.kafka_io import InMemoryBroker, run_consumer_loop
from newsner.linking import EntityLinker, lemma
from newsner.ner import EnsembleStrategy, GazetteerStrategy, Mention, NerStrategy, SpacyStrategy
from newsner.pipeline import ArticlePipeline, RepoWriter, SearchIndexer, TrendDetector, clean
from newsner.storage import InMemoryIndex, InMemoryRepo

TEXT = "Глава Сбербанка Андрей Корнилов выступил на ПМЭФ в Петербурге. Корнилов встретился с представителями Яндекса."


@pytest.fixture(scope="module")
def spacy_s():
    return SpacyStrategy()


def test_datagen_spans_match_text():
    for a in make_articles(20, "train", 3):
        for s, e, t, eid in a["spans"]:
            assert a["text"][s:e].strip() == a["text"][s:e] and eid.startswith(t)


def test_train_and_test_use_different_persons():
    tr = {s[3] for a in make_articles(200, "train", 1) for s in a["spans"] if s[2] == "PER"}
    te = {s[3] for a in make_articles(200, "test", 2) for s in a["spans"] if s[2] == "PER"}
    assert tr and te and not tr & te


def test_gazetteer_finds_inflected_forms_and_ids():
    ms = GazetteerStrategy().extract(TEXT)
    got = {(m.text, m.type, m.entity_id) for m in ms}
    assert ("Сбербанка", "ORG", "ORG:sber") in got and ("ПМЭФ", "EVENT", "EVENT:spief") in got
    assert ("Петербурге", "LOC", "LOC:spb") in got


def test_ensemble_prefers_longer_span(spacy_s):
    class Short(NerStrategy):
        def extract(self, text):
            return [Mention(6, 15, "PER", "Мельников", "short")]

    class Long(NerStrategy):
        def extract(self, text):
            return [Mention(0, 15, "PER", "Павел Мельников", "long")]

    ms = EnsembleStrategy([Short(), Long()]).extract("Павел Мельников уехал")
    assert [m.text for m in ms] == ["Павел Мельников"]


def test_spacy_finds_unknown_person(spacy_s):
    ms = EnsembleStrategy([GazetteerStrategy(), spacy_s]).extract("Ольга Белова возглавила совет директоров Газпрома.")
    assert ("Ольга Белова", "PER") in {(m.text, m.type) for m in ms}


def test_linking_aliases_and_coreference(spacy_s):
    linker = EntityLinker()
    ms = linker.link_document(EnsembleStrategy([GazetteerStrategy(), spacy_s]).extract(
        "Сбер и ПАО «Сбербанк» — один банк. Глеб Арсеньев приехал в Казань. Арсеньев остался доволен."))
    ids = {m.text: m.entity_id for m in ms}
    assert ids["Сбер"] == ids["ПАО «Сбербанк»"] == "ORG:sber"
    assert ids["Глеб Арсеньев"].startswith("PER:new:") and ids["Арсеньев"] == ids["Глеб Арсеньев"]


def test_lemma_normalizes_case():
    assert lemma("Москве") == lemma("Москвой") == "москва"


def test_clean_html():
    assert clean("<p>Привет&nbsp;мир</p>  <b>!</b>") == "Привет мир !"


def test_pipeline_observers_and_kafka_flow(spacy_s):
    from services.workers import IndexHandler, NerHandler

    broker = InMemoryBroker(3)
    prod = broker.producer()
    arts = make_articles(30, "test", 5)
    for a in arts:
        prod.send("news.raw", {"id": a["id"], "text": a["text"]}, key=a["id"])
    prod.send("news.raw", {"text": "без id"}, key="x")  # битое сообщение → DLQ
    pipe = ArticlePipeline(EnsembleStrategy([GazetteerStrategy(), spacy_s]), EntityLinker())
    n = run_consumer_loop(broker.consumer("news.raw", group_id="ner-extractor"), NerHandler(pipe, prod), producer=prod,
                          dlq_topic="news.raw.dlq", once=True, max_retries=1)
    assert n == 30 and len(broker.messages("news.raw.dlq")) == 1
    repo, idx = InMemoryRepo(), InMemoryIndex()
    run_consumer_loop(broker.consumer("news.entities", group_id="entity-indexer"),
                      IndexHandler([RepoWriter(repo), SearchIndexer(idx), TrendDetector(prod, window=30, threshold=5)]), once=True)
    assert len(repo.articles) == 30 and len(idx.docs) == 30
    top = repo.find_entities(type_="ORG")[0]
    card = repo.entity(top["id"])
    assert card["mentions"] >= 2 and card["related"] and idx.search(entity_id=top["id"])
    assert broker.messages("entities.trending")


def test_api_extract_and_search(spacy_s, monkeypatch):
    from fastapi.testclient import TestClient

    import services.api as api

    monkeypatch.setenv("NER_STRATEGY", "ensemble")
    api.deps.cache_clear()
    c = TestClient(api.app)
    h = {"X-API-Token": "dev-token"}
    r = c.post("/v1/extract", json={"text": TEXT}, headers=h)
    assert r.status_code == 200
    ents = {e["id"] for e in r.json()["entities"]}
    assert {"ORG:sber", "EVENT:spief", "LOC:spb", "ORG:yandex"} <= ents
    assert c.post("/v1/articles", json={"text": TEXT}, headers=h).json()["status"] == "queued"
    assert c.post("/v1/extract", json={"text": "коротко"}, headers=h).status_code == 422
    assert c.get("/v1/entities/NOPE", headers=h).status_code == 404
    assert c.get("/v1/search?q=x").status_code == 401
