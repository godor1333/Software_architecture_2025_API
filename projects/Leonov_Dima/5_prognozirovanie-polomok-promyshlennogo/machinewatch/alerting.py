"""Сервис тревог: Observer + Circuit Breaker.

AlertService получает прогнозы, применяет гистерезис (тревога при p ≥ порога, повторная — не раньше cooldown,
и только если станок успел «успокоиться» ниже порога − 0.1) и уведомляет подписчиков. Внешний вебхук
(MES/Telegram/e-mail-шлюз) вызывается через Circuit Breaker: если он недоступен, тревоги не теряются —
они сохранены в БД и опубликованы в Kafka, а вызовы вебхука временно пропускаются.
"""
from __future__ import annotations

import json
import logging
import urllib.request
from typing import Callable

from .resilience import CircuitBreaker

log = logging.getLogger(__name__)

REASONS = [("vib_vs_baseline", 1.5, "вибрация выше нормы станка в {v:.1f} раза"), ("vib_slope_6h", 0.15, "вибрация растёт ({v:+.2f} мм/с в час)"),
           ("temp_vs_baseline", 4.0, "температура выше нормы на {v:.1f} °C"), ("rpm_drop", 0.015, "обороты просели на {p:.1f}%"),
           ("current_vs_baseline", 2.0, "ток выше нормы на {v:.1f} А")]


def explain(f: dict) -> list[str]:
    return [t.format(v=f[k], p=f[k] * 100) for k, lim, t in REASONS if f.get(k, 0) >= lim]


class AlertService:
    def __init__(self, threshold: float = 0.5, cooldown_s: float = 6 * 3600) -> None:
        self.threshold, self.cooldown = threshold, cooldown_s
        self.subscribers: list[Callable[[dict], None]] = []
        self.state: dict[str, dict] = {}  # machine_id → {"last_alert": ts, "armed": bool}

    def subscribe(self, fn: Callable[[dict], None]) -> "AlertService":
        self.subscribers.append(fn)
        return self

    def on_prediction(self, p: dict) -> dict | None:
        st = self.state.setdefault(p["machine_id"], {"last_alert": -1e18, "armed": True})
        if p["probability"] < self.threshold - 0.1:
            st["armed"] = True
        if p["probability"] < self.threshold or not st["armed"] or p["ts"] - st["last_alert"] < self.cooldown:
            return None
        st.update(last_alert=p["ts"], armed=False)
        alert = {"machine_id": p["machine_id"], "ts": p["ts"], "probability": round(p["probability"], 3),
                 "severity": "critical" if p["probability"] >= 0.85 else "warning", "reasons": explain(p["features"])}
        for fn in self.subscribers:
            try:
                fn(alert)
            except Exception as e:  # noqa: BLE001 — сбой одного подписчика не мешает остальным
                log.warning("alert subscriber failed: %s", e)
        return alert


class WebhookNotifier:
    def __init__(self, url: str, breaker: CircuitBreaker | None = None, timeout: float = 3.0) -> None:
        self.url, self.timeout = url, timeout
        self.breaker = breaker or CircuitBreaker("webhook", failure_threshold=3, reset_timeout=60)
        self.skipped = 0

    def _post(self, alert):
        req = urllib.request.Request(self.url, data=json.dumps(alert, ensure_ascii=False).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=self.timeout).read()

    def __call__(self, alert):
        def skip(_):
            self.skipped += 1

        self.breaker.call(self._post, alert, fallback=skip)
