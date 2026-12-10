"""Strategy: извлечение именованных сущностей (PER, ORG, LOC, EVENT) с общим интерфейсом extract(text) -> [Mention].

SpacyStrategy     — предобученная модель spaCy ru_core_news_sm (PER/ORG/LOC, без EVENT);
GazetteerStrategy — словарь известных сущностей со всеми падежными формами, поиск самого длинного совпадения;
HFStrategy        — Hugging Face BertForTokenClassification (BIO-разметка), обучена в newsner.train;
EnsembleStrategy  — объединение стратегий с приоритетами (словарь точнее для известных, spaCy — для новых имён).
"""
from __future__ import annotations

import os
import re
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from pathlib import Path

from .kb import full_kb

MODELS = Path(__file__).resolve().parent.parent / "models"
TYPES = ["PER", "ORG", "LOC", "EVENT"]


@dataclass
class Mention:
    start: int
    end: int
    type: str
    text: str
    source: str
    score: float = 1.0
    entity_id: str | None = None

    def as_dict(self):
        return asdict(self)


class NerStrategy(ABC):
    name = "base"

    @abstractmethod
    def extract(self, text: str) -> list[Mention]: ...


class SpacyStrategy(NerStrategy):
    name = "spacy"
    MAP = {"PER": "PER", "ORG": "ORG", "LOC": "LOC"}

    def __init__(self, model: str = "ru_core_news_sm") -> None:
        import spacy

        self.nlp = spacy.load(model, disable=["parser"])

    def extract(self, text):
        return [Mention(e.start_char, e.end_char, self.MAP[e.label_], e.text, self.name, 0.8)
                for e in self.nlp(text).ents if e.label_ in self.MAP]


class GazetteerStrategy(NerStrategy):
    """Словарь: все формы и алиасы известных сущностей → (тип, id). Совпадения по границам слов, самые длинные."""
    name = "gazetteer"

    def __init__(self, kb: list[dict] | None = None) -> None:
        self.index: dict[str, tuple[str, str]] = {}
        for e in kb or full_kb():
            for forms in [e["forms"]] + e.get("aliases", []):
                for f in forms:
                    self.index[f] = (e["type"], e["id"])
        keys = sorted(self.index, key=len, reverse=True)
        self.rx = re.compile(r"(?<![\w«])(" + "|".join(map(re.escape, keys)) + r")(?![\w»])")

    def extract(self, text):
        out = []
        for m in self.rx.finditer(text):
            t, eid = self.index[m.group(1)]
            out.append(Mention(m.start(), m.end(), t, m.group(1), self.name, 0.95, eid))
        return out


class HFStrategy(NerStrategy):
    name = "hf-bert"

    def __init__(self, path: str | Path | None = None) -> None:
        import torch
        from transformers import AutoModelForTokenClassification, PreTrainedTokenizerFast

        path = Path(path or os.getenv("HF_NER_MODEL", MODELS / "hf_ner"))
        torch.set_num_threads(int(os.getenv("TORCH_THREADS", 2)))
        self.torch = torch
        self.tok = PreTrainedTokenizerFast.from_pretrained(str(path))
        self.model = AutoModelForTokenClassification.from_pretrained(str(path)).eval()
        self.id2label = self.model.config.id2label

    def extract(self, text):
        enc = self.tok(text, return_offsets_mapping=True, truncation=True, max_length=512, return_tensors="pt")
        offs = enc.pop("offset_mapping")[0].tolist()
        with self.torch.no_grad():
            probs = self.torch.softmax(self.model(**enc).logits[0], -1)
        conf, ids = probs.max(-1)
        out: list[Mention] = []
        cur = None
        for (s, e), i, c in zip(offs, ids.tolist(), conf.tolist()):
            if s == e:
                continue
            lab = self.id2label[i]
            if lab.startswith("B-") or (lab.startswith("I-") and (cur is None or cur.type != lab[2:] or s - cur.end > 1)):
                if cur:
                    out.append(cur)
                cur = Mention(s, e, lab[2:], "", self.name, c)
            elif lab.startswith("I-") and cur:
                cur.end, cur.score = e, min(cur.score, c)
            else:
                if cur:
                    out.append(cur)
                cur = None
        if cur:
            out.append(cur)
        for m in out:  # расширяем до границ слова и захватываем закрывающую кавычку
            while m.end < len(text) and (text[m.end].isalnum() or text[m.end] in "-»"):
                m.end += 1
            m.text = text[m.start:m.end]
        return out


class EnsembleStrategy(NerStrategy):
    """Объединение спанов: при пересечении побеждает более длинный спан («Павел Мельников» от spaCy
    поглощает «Мельников» из словаря), при равной длине — стратегия с более высоким приоритетом (раньше в списке)."""
    name = "ensemble"

    def __init__(self, strategies: list[NerStrategy]) -> None:
        self.strategies = strategies
        self.name = "+".join(s.name for s in strategies)

    def extract(self, text):
        cands = [(m, prio) for prio, s in enumerate(self.strategies) for m in s.extract(text)]
        cands.sort(key=lambda x: (-(x[0].end - x[0].start), x[1]))
        taken: list[Mention] = []
        for m, _ in cands:
            if all(m.end <= t.start or m.start >= t.end for t in taken):
                taken.append(m)
        return sorted(taken, key=lambda m: m.start)


def make_strategy(name: str | None = None) -> NerStrategy:
    name = name or os.getenv("NER_STRATEGY", "ensemble")
    hf_ok = (MODELS / "hf_ner" / "config.json").exists()
    if name == "spacy":
        return SpacyStrategy()
    if name == "gazetteer":
        return GazetteerStrategy()
    if name == "hf" and hf_ok:
        return HFStrategy()
    # по результатам оценки (models/metrics.json) лучшая комбинация — словарь + spaCy; HF-модель подключается опцией
    return EnsembleStrategy([GazetteerStrategy(), SpacyStrategy()] + ([HFStrategy()] if name == "ensemble+hf" and hf_ok else []))
