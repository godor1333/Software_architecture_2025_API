"""Демо-поток сообщений чата в Kafka."""
import sys
import time

from chatguard.datagen import make_dataset
from chatguard.kafka_io import make_producer

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    p = make_producer()
    for m in make_dataset(n, seed=42, split="all"):
        p.send("chat.messages", {k: m[k] for k in ("message_id", "player_id", "channel_id", "text")}, key=m["channel_id"])
        time.sleep(0.002)
    p.flush()
    print("sent", n)
