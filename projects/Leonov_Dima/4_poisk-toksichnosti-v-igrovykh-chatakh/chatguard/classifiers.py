"""Strategy: мульти-лейбл классификаторы сообщений: predict(texts) -> [{insult, threat, spam}] (вероятности).

TfidfStrategy — TF-IDF символьных n-грамм + логистическая регрессия (по классификатору на метку), baseline;
HFStrategy    — Hugging Face BertForSequenceClassification (problem_type=multi_label_classification), обучена в train.py.
Обе стратегии получают текст после normalize(): обфускация снимается до модели.
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path

from .normalize import normalize

LABELS = ["insult", "threat", "spam"]
MODELS = Path(__file__).resolve().parent.parent / "models"


class ToxicityStrategy(ABC):
    name = "base"

    @abstractmethod
    def predict(self, texts: list[str]) -> list[dict[str, float]]: ...


class TfidfModel:
    """Обученный TF-IDF + по LogReg на метку; .estimators_[k].predict_proba(texts) для каждой метки."""

    def __init__(self, pipe) -> None:
        self.vec, ovr = pipe[0], pipe[1]
        self.estimators_ = [_LabelModel(self.vec, e) for e in ovr.estimators_]


class _LabelModel:
    def __init__(self, vec, est) -> None:
        self.vec, self.est = vec, est

    def predict_proba(self, texts):
        return self.est.predict_proba(self.vec.transform(texts))


class TfidfStrategy(ToxicityStrategy):
    name = "tfidf-logreg"

    def __init__(self, path: str | Path | None = None, model=None) -> None:
        import joblib

        self.model = model or joblib.load(path or MODELS / "tfidf_logreg.joblib")

    def predict(self, texts):
        probs = [est.predict_proba([normalize(t) for t in texts])[:, 1] for est in self.model.estimators_]
        return [{l: float(probs[k][i]) for k, l in enumerate(LABELS)} for i in range(len(texts))]


class HFStrategy(ToxicityStrategy):
    name = "hf-bert"

    def __init__(self, path: str | Path | None = None) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, PreTrainedTokenizerFast

        path = str(path or os.getenv("HF_MODEL", MODELS / "hf_toxic"))
        torch.set_num_threads(int(os.getenv("TORCH_THREADS", 2)))
        self.torch = torch
        self.tok = PreTrainedTokenizerFast.from_pretrained(path)
        self.model = AutoModelForSequenceClassification.from_pretrained(path).eval()

    def predict(self, texts):
        enc = self.tok([normalize(t) for t in texts], padding=True, truncation=True, max_length=64, return_tensors="pt")
        with self.torch.no_grad():
            p = self.torch.sigmoid(self.model(**enc).logits).numpy()
        return [{l: float(row[k]) for k, l in enumerate(LABELS)} for row in p]


def make_strategy(name: str | None = None) -> ToxicityStrategy:
    # по умолчанию TF-IDF: на новой лексике (OOD) она даёт 0% ложных срабатываний против 61% у BERT, обученного с нуля
    name = name or os.getenv("TOX_MODEL", "tfidf")
    if name == "hf" and (MODELS / "hf_toxic" / "config.json").exists():
        return HFStrategy()
    return TfidfStrategy()
