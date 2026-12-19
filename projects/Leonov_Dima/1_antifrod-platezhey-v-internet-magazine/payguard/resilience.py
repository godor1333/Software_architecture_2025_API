"""Circuit Breaker: защита скоринга от падений/таймаутов внешних зависимостей (модель, Redis, ClickHouse).

CLOSED → (failure_threshold ошибок подряд) → OPEN: вызовы сразу уходят в fallback
OPEN → (через reset_timeout) → HALF_OPEN: один пробный вызов; успех → CLOSED, ошибка → OPEN.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable


class CircuitOpenError(RuntimeError):
    pass


class CircuitBreaker:
    CLOSED, OPEN, HALF_OPEN = "closed", "open", "half_open"

    def __init__(self, name: str, failure_threshold: int = 5, reset_timeout: float = 30.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.name, self.failure_threshold, self.reset_timeout, self.clock = name, failure_threshold, reset_timeout, clock
        self.state, self.failures, self.opened_at = self.CLOSED, 0, 0.0
        self._lock = threading.Lock()

    def call(self, fn: Callable[..., Any], *args: Any, fallback: Callable[..., Any] | None = None, **kw: Any) -> Any:
        with self._lock:
            if self.state == self.OPEN:
                if self.clock() - self.opened_at >= self.reset_timeout:
                    self.state = self.HALF_OPEN
                else:
                    if fallback:
                        return fallback(*args, **kw)
                    raise CircuitOpenError(self.name)
        try:
            result = fn(*args, **kw)
        except Exception:
            with self._lock:
                self.failures += 1
                if self.state == self.HALF_OPEN or self.failures >= self.failure_threshold:
                    self.state, self.opened_at = self.OPEN, self.clock()
            if fallback:
                return fallback(*args, **kw)
            raise
        with self._lock:
            self.state, self.failures = self.CLOSED, 0
        return result
