import time
from config import settings
from models import ProcessedPaper, RawPaperInput
from nlp.deduplicator import PaperDeduplicator
from patterns.adapter import ElasticsearchIndexAdapter, PostgreSQLPapersAdapter
from patterns.repository import IPaperRepository
from patterns.strategy import ISummarizationStrategy


class PaperSummarizationPipeline:
    """Паттерн Pipeline: нормализация -> дедупликация -> структурированная суммаризация -> индексация."""

    def __init__(
        self,
        deduplicator: PaperDeduplicator,
        strategy: ISummarizationStrategy,
        es_adapter: ElasticsearchIndexAdapter,
        pg_adapter: PostgreSQLPapersAdapter,
        repository: IPaperRepository,
    ) -> None:
        self.deduplicator = deduplicator
        self.strategy = strategy
        self.es_adapter = es_adapter
        self.pg_adapter = pg_adapter
        self.repository = repository

    def run(self, raw: RawPaperInput) -> ProcessedPaper:
        t0 = time.perf_counter()
        if not raw.title.strip() or not raw.abstract.strip():
            raise ValueError("Paper title and abstract must be non-empty")

        content_hash, dup_of = self.deduplicator.check_and_register(raw)
        self.pg_adapter.insert_audit(raw.paper_id, content_hash, dup_of is not None)

        if dup_of is not None:
            res = ProcessedPaper(
                paper_id=raw.paper_id,
                source=raw.source,
                external_id=raw.external_id,
                title=raw.title,
                authors=raw.authors,
                year=raw.year,
                category=raw.category,
                content_hash=content_hash,
                is_duplicate=True,
                duplicate_of=dup_of,
                strategy_used="deduplicated",
                processing_time_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )
            self.repository.save(res)
            return res

        annotation = self.strategy.summarize(raw)
        res = ProcessedPaper(
            paper_id=raw.paper_id,
            source=raw.source,
            external_id=raw.external_id,
            title=raw.title,
            authors=raw.authors,
            year=raw.year,
            category=raw.category,
            content_hash=content_hash,
            is_duplicate=False,
            annotation=annotation,
            strategy_used=type(self.strategy).__name__,
            processing_time_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )
        self.es_adapter.index_paper(res)
        self.repository.save(res)
        return res
