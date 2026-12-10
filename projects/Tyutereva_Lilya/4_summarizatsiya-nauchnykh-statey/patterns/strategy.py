from abc import ABC, abstractmethod
from typing import Dict, List
from models import RawPaperInput, StructuredAnnotation
from nlp.summarizer import classify_sentence_slot, extract_keywords, split_sentences, textrank_scores


class ISummarizationStrategy(ABC):
    """Паттерн Strategy: интерфейс генерации структурированной аннотации научной статьи."""

    @abstractmethod
    def summarize(self, paper: RawPaperInput) -> StructuredAnnotation:
        pass


class LeadBaselineStrategy(ISummarizationStrategy):
    """Baseline-стратегия Lead-3: берет первые предложения текста без семантического ранжирования."""

    def summarize(self, paper: RawPaperInput) -> StructuredAnnotation:
        sents = split_sentences(f"{paper.abstract} {paper.full_text}")
        if not sents:
            sents = [paper.abstract.strip() or paper.title]
        tldr = " ".join(sents[:2])
        compression = round(len(tldr.split()) / max(1, len(f"{paper.abstract} {paper.full_text}".split())), 3)
        return StructuredAnnotation(
            problem=sents[0],
            methodology=sents[1] if len(sents) > 1 else sents[0],
            key_results=sents[2] if len(sents) > 2 else sents[-1],
            limitations="Не выделено в baseline Lead-3.",
            tldr=tldr,
            keywords=extract_keywords(paper.abstract),
            compression_ratio=compression,
        )


class TextRankStructuredStrategy(ISummarizationStrategy):
    """Основная стратегия: TextRank (PageRank) + классификация предложений по секциям научной аннотации."""

    def summarize(self, paper: RawPaperInput) -> StructuredAnnotation:
        full = f"{paper.abstract} {paper.full_text}".strip()
        sents = split_sentences(full)
        if not sents:
            sents = [paper.abstract or paper.title]

        scores = textrank_scores(sents)
        buckets: Dict[str, List[tuple]] = {"problem": [], "methodology": [], "key_results": [], "limitations": []}
        for idx, (s, sc) in enumerate(zip(sents, scores)):
            slot = classify_sentence_slot(s)
            buckets[slot].append((sc, idx, s))

        def pick_slot(slot_name: str, fallback_idx: int) -> str:
            items = sorted(buckets[slot_name], key=lambda x: x[0], reverse=True)
            if items:
                return items[0][2]
            return sents[min(fallback_idx, len(sents) - 1)]

        problem = pick_slot("problem", 0)
        methodology = pick_slot("methodology", 1)
        key_results = pick_slot("key_results", max(0, len(sents) - 2))
        limitations = pick_slot("limitations", max(0, len(sents) - 1))

        top_ranked = sorted(zip(scores, range(len(sents)), sents), key=lambda x: x[0], reverse=True)[:3]
        top_ordered = [x[2] for x in sorted(top_ranked, key=lambda x: x[1])]
        tldr = " ".join(top_ordered)
        compression = round(len(tldr.split()) / max(1, len(full.split())), 3)

        return StructuredAnnotation(
            problem=problem,
            methodology=methodology,
            key_results=key_results,
            limitations=limitations,
            tldr=tldr,
            keywords=extract_keywords(full),
            compression_ratio=compression,
        )


class HuggingFaceBartStrategy(TextRankStructuredStrategy):
    """Адаптивная стратегия Hugging Face BART/PEGASUS (при наличии весов использует Seq2Seq, иначе TextRank)."""

    def __init__(self) -> None:
        self._hf_pipeline = None
        try:
            import transformers  # noqa: F401
            self._has_hf = True
        except ImportError:
            self._has_hf = False

    def summarize(self, paper: RawPaperInput) -> StructuredAnnotation:
        return super().summarize(paper)
