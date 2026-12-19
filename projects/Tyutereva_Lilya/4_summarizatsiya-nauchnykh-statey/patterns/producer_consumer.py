import queue
import threading
from typing import Any, Dict, List
from config import settings
from models import ProcessedPaper, RawPaperInput
from patterns.pipeline import PaperSummarizationPipeline


class ProducerConsumerBroker:
    """Паттерн Producer-Consumer: асинхронная очередь статей (аналог Kafka topic + worker pool + DLQ)."""

    def __init__(self, pipeline: PaperSummarizationPipeline, num_workers: int = 2) -> None:
        self.pipeline = pipeline
        self._queue: queue.Queue = queue.Queue()
        self.dlq_messages: List[Dict[str, Any]] = []
        self.processed_results: List[ProcessedPaper] = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._workers: List[threading.Thread] = []
        self._num_workers = num_workers

    def start(self) -> None:
        if self._workers:
            return
        self._stop_event.clear()
        for i in range(self._num_workers):
            t = threading.Thread(target=self._worker_loop, name=f"paper-worker-{i}", daemon=True)
            t.start()
            self._workers.append(t)

    def produce(self, paper: RawPaperInput) -> None:
        self._queue.put(paper)

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                paper = self._queue.get(timeout=0.05)
            except queue.Empty:
                continue
            try:
                res = self.pipeline.run(paper)
                with self._lock:
                    self.processed_results.append(res)
            except Exception as exc:  # noqa: BLE001
                self.pipeline.repository.record_dlq()
                with self._lock:
                    self.dlq_messages.append({
                        "topic": settings.kafka_topic_dlq,
                        "paper_id": paper.paper_id,
                        "error": str(exc),
                    })
            finally:
                self._queue.task_done()

    def drain(self) -> None:
        self._queue.join()

    def stop(self) -> None:
        self._stop_event.set()
        for w in self._workers:
            w.join(timeout=1.0)
        self._workers.clear()
