"""Kafka-воркеры (Producer–Consumer).

writer    : telemetry.raw → пакетная запись в TimescaleDB (COPY)                   группа telemetry-writer
predictor : telemetry.raw → окна признаков по станку → модель → predictions          группа failure-predictor
alerter   : predictions → прогнозы в БД, тревоги (Observer: БД, Kafka alerts, вебхук) группа alerter
Ключ сообщений — machine_id: все показания станка попадают в одну партицию и одному consumer'у (состояние окна корректно).
Запуск: python -m services.workers writer|predictor|alerter
"""
from __future__ import annotations

import logging
import os
import sys

from machinewatch.alerting import AlertService, WebhookNotifier
from machinewatch.kafka_io import make_consumer, make_producer, run_consumer_loop
from machinewatch.models import make_model
from machinewatch.service import PredictorService
from machinewatch.storage import make_repo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


class WriterHandler:
    def __init__(self, repo) -> None:
        self.repo = repo

    def handle_batch(self, batch):
        self.repo.write_telemetry([m.json() for m in batch])

    def __call__(self, msg):
        self.repo.write_telemetry([msg.json()])


class PredictorHandler:
    def __init__(self, svc: PredictorService, producer) -> None:
        self.svc, self.producer = svc, producer

    def __call__(self, msg):
        p = self.svc.add(msg.json())
        if p:
            self.producer.send("predictions", p, key=p["machine_id"])


class AlerterHandler:
    def __init__(self, repo, alerts: AlertService) -> None:
        self.repo, self.alerts = repo, alerts

    def __call__(self, msg):
        p = msg.json()
        self.repo.write_prediction(p)
        self.alerts.on_prediction(p)


def build_alerts(repo, producer) -> AlertService:
    thr = float(os.getenv("ALERT_THRESHOLD", 0) or 0) or getattr(make_model(), "threshold", 0.5)
    svc = AlertService(threshold=thr)
    svc.subscribe(lambda a: producer.send("alerts", repo.create_alert(a), key=a["machine_id"]))
    if os.getenv("ALERT_WEBHOOK"):
        svc.subscribe(WebhookNotifier(os.getenv("ALERT_WEBHOOK")))
    return svc


def main(role: str) -> None:
    producer, repo = make_producer(), make_repo()
    if role == "writer":
        c, h = make_consumer("telemetry.raw", group_id="telemetry-writer"), WriterHandler(repo)
    elif role == "predictor":
        c, h = make_consumer("telemetry.raw", group_id="failure-predictor"), PredictorHandler(PredictorService(make_model()), producer)
    elif role == "alerter":
        c, h = make_consumer("predictions", group_id="alerter"), AlerterHandler(repo, build_alerts(repo, producer))
    else:
        raise SystemExit(role)
    run_consumer_loop(c, h, producer=producer, dlq_topic="predictions.dlq" if role == "alerter" else "telemetry.raw.dlq")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "predictor")
