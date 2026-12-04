"""Воркер сегментации (consumer очереди seg_jobs). Несколько реплик безопасно работают параллельно (SKIP LOCKED)."""
from __future__ import annotations

import logging
import time

from tumorseg.facade import TumorSegFacade
from tumorseg.models import make_strategy
from tumorseg.storage import make_repo, make_storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("worker")


def run(facade: TumorSegFacade, once: bool = False, idle_sleep: float = 1.0) -> int:
    n = 0
    while True:
        sid = facade.queue.pop()
        if sid is None:
            if once:
                return n
            time.sleep(idle_sleep)
            continue
        try:
            res = facade.process(sid)
            facade.queue.done(sid, True)
            log.info("study %s: %.2f ml in %s ms", sid, res["tumor_volume_ml"] or 0, res["processing_ms"])
        except Exception as e:  # noqa: BLE001
            log.exception("study %s failed", sid)
            facade.fail(sid, str(e))
            facade.queue.done(sid, False, str(e))
        n += 1


if __name__ == "__main__":
    repo = make_repo()
    run(TumorSegFacade(make_storage(), repo, repo, make_strategy()))
