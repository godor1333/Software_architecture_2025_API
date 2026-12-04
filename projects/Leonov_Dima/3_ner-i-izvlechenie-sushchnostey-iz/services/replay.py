"""Демо-поток: синтетические новостные статьи в Kafka news.raw."""
import sys
import time

from newsner.datagen import make_articles
from newsner.kafka_io import make_producer

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    p = make_producer()
    for a in make_articles(n, "test", seed=7):
        p.send("news.raw", {"id": a["id"], "title": a["title"], "text": a["text"], "source": "demo"}, key=a["id"])
        time.sleep(0.01)
    p.flush()
    print("sent", n)
