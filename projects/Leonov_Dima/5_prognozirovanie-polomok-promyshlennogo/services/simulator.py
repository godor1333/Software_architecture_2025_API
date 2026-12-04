"""Симулятор цеха: поток телеметрии N станков в Kafka telemetry.raw (ускоренное время).

python -m services.simulator --machines 20 --days 5 --speed 600   # 600 минут симуляции в секунду
"""
import argparse
import time

from machinewatch.datagen import fleet, simulate
from machinewatch.kafka_io import make_producer

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--machines", type=int, default=20)
    ap.add_argument("--days", type=float, default=5)
    ap.add_argument("--speed", type=float, default=600)
    a = ap.parse_args()
    p = make_producer()
    minutes = int(a.days * 1440)
    t0 = time.time() - minutes * 60  # данные «за последние N дней», чтобы они попадали в окно дашборда
    streams = [simulate(sp, minutes, seed=900 + i, start_ts=t0)[0] for i, sp in enumerate(fleet(a.machines, seed=7))]
    for k in range(minutes):
        for s in streams:
            if k < len(s):
                p.send("telemetry.raw", s[k], key=s[k]["machine_id"])
        if a.speed and k % 60 == 0:
            time.sleep(60 / a.speed)
    p.flush()
    print("sent", sum(min(len(s), minutes) for s in streams), "readings")
