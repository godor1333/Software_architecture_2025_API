"""Генерирует синтетический поток транзакций и публикует его в Kafka (демо и нагрузка)."""
import sys
import time

from payguard.datagen import Generator
from payguard.kafka_io import make_producer

if __name__ == "__main__":
    n, rate = int(sys.argv[1]) if len(sys.argv) > 1 else 5000, float(sys.argv[2]) if len(sys.argv) > 2 else 500
    p = make_producer()
    for i, t in enumerate(Generator(n_users=500, seed=99).stream(n)):
        p.send("transactions.incoming", t.as_event(), key=t.user_id)
        if rate and i % 100 == 0:
            time.sleep(100 / rate)
    p.flush()
    print("sent", n, "transactions")
