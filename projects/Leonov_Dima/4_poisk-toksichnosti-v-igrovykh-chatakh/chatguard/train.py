"""Обучение и сравнение классификаторов токсичности.

Обучение: 12 000 сообщений. Две тестовые выборки по 3 000:
* test (основная) — новые сообщения из того же словаря и шаблонов (новые сочетания, обфускации, регистр);
* test_ood — оскорбления, угрозы, спам-шаблоны, домены и «игровые» фразы, которых не было в обучении:
  показывает, насколько модель переносится на новую лексику (честная оценка ограничений). Метки независимы (multi-label).
Модели: TF-IDF (символьные n-граммы 2–5) + LogReg — baseline; Hugging Face BERT (4 слоя, обучен с нуля).
Запуск: python -m chatguard.train
"""
from __future__ import annotations

import json
import random
import time
from pathlib import Path

import numpy as np

from .classifiers import LABELS, MODELS, HFStrategy, TfidfModel, TfidfStrategy
from .datagen import make_dataset
from .normalize import normalize

ROOT = Path(__file__).resolve().parent.parent


def train_tfidf(train):
    import joblib
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.multiclass import OneVsRestClassifier
    from sklearn.pipeline import make_pipeline

    pipe = make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=2, sublinear_tf=True, max_features=60000),
                         OneVsRestClassifier(LogisticRegression(C=8, max_iter=2000, class_weight="balanced")))
    pipe.fit([normalize(m["text"]) for m in train], np.array([[m[l] for l in LABELS] for m in train]))
    MODELS.mkdir(exist_ok=True)
    joblib.dump(TfidfModel(pipe), MODELS / "tfidf_logreg.joblib")
    return TfidfModel(pipe)


def train_hf(train, epochs=3):
    import torch
    from tokenizers import Tokenizer, models, normalizers, pre_tokenizers, trainers
    from tokenizers.processors import TemplateProcessing
    from transformers import BertConfig, BertForSequenceClassification, PreTrainedTokenizerFast

    torch.manual_seed(0)
    torch.set_num_threads(2)
    texts = [normalize(m["text"]) for m in train]
    tk = Tokenizer(models.WordPiece(unk_token="[UNK]"))
    tk.normalizer = normalizers.NFC()
    tk.pre_tokenizer = pre_tokenizers.BertPreTokenizer()
    tk.train_from_iterator(texts, trainers.WordPieceTrainer(vocab_size=3000, special_tokens=["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"]))
    tk.post_processor = TemplateProcessing(single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 2), ("[SEP]", 3)])
    tok = PreTrainedTokenizerFast(tokenizer_object=tk, unk_token="[UNK]", pad_token="[PAD]", cls_token="[CLS]", sep_token="[SEP]",
                                  mask_token="[MASK]")
    cfg = BertConfig(vocab_size=tok.vocab_size, hidden_size=128, num_hidden_layers=4, num_attention_heads=4, intermediate_size=256,
                     max_position_embeddings=128, num_labels=3, problem_type="multi_label_classification",
                     id2label=dict(enumerate(LABELS)), label2id={l: i for i, l in enumerate(LABELS)})
    model = BertForSequenceClassification(cfg)
    y = torch.tensor([[m[l] for l in LABELS] for m in train], dtype=torch.float32)
    enc = tok(texts, padding=True, truncation=True, max_length=48, return_tensors="pt")
    opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=0.01)
    n, bs = len(texts), 64
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, total_steps=epochs * ((n + bs - 1) // bs))
    hist = []
    for ep in range(epochs):
        perm = torch.randperm(n)
        tot, t0 = 0.0, time.time()
        model.train()
        for i in range(0, n, bs):
            idx = perm[i:i + bs]
            out = model(input_ids=enc["input_ids"][idx], attention_mask=enc["attention_mask"][idx], labels=y[idx])
            opt.zero_grad()
            out.loss.backward()
            opt.step()
            sched.step()
            tot += out.loss.item() * len(idx)
        hist.append({"epoch": ep + 1, "loss": round(tot / n, 4), "sec": round(time.time() - t0, 1)})
        print(hist[-1], flush=True)
    model.save_pretrained(MODELS / "hf_toxic")
    tok.save_pretrained(MODELS / "hf_toxic")
    return hist, int(sum(p.numel() for p in model.parameters()))


def evaluate(strategy, test):
    from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score

    t0 = time.time()
    P = []
    for i in range(0, len(test), 256):
        P += strategy.predict([m["text"] for m in test[i:i + 256]])
    ms = (time.time() - t0) * 1000 / len(test)
    out = {}
    for l in LABELS:
        y = np.array([m[l] for m in test])
        p = np.array([x[l] for x in P])
        out[l] = {"precision": round(precision_score(y, p >= .5), 4), "recall": round(recall_score(y, p >= .5), 4),
                  "f1": round(f1_score(y, p >= .5), 4), "pr_auc": round(average_precision_score(y, p), 4), "support": int(y.sum())}
    hard = [i for i, m in enumerate(test) if not any(m[l] for l in LABELS)]
    out["false_positive_rate_clean"] = round(float(np.mean([max(P[i].values()) >= .5 for i in hard])), 4)
    out["macro_f1"] = round(float(np.mean([out[l]["f1"] for l in LABELS])), 4)
    out["ms_per_message"] = round(ms, 3)
    return out


def main():
    train = make_dataset(12000, seed=1, split="train")
    test = make_dataset(3000, seed=2, split="train")
    ood = make_dataset(3000, seed=3, split="test")
    tf = train_tfidf(train)
    hist, params = train_hf(train)
    res = {"n_train": len(train), "n_test": len(test), "label_share_train": {l: round(float(np.mean([m[l] for m in train])), 4) for l in LABELS},
           "hf_params": params, "hf_history": hist,
           "models": {"TF-IDF + LogReg (baseline)": evaluate(TfidfStrategy(model=tf), test), "HF BERT": evaluate(HFStrategy(), test)},
           "ood": {"TF-IDF + LogReg (baseline)": evaluate(TfidfStrategy(model=tf), ood), "HF BERT": evaluate(HFStrategy(), ood)}}
    (MODELS / "metrics.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
    _plot(res)
    return res


def _plot(res):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    names = list(res["models"])
    fig, axs = plt.subplots(1, 2, figsize=(11, 3.8), sharey=True)
    for ax, key, title in [(axs[0], "models", "Тест (знакомая лексика)"), (axs[1], "ood", "Тест OOD (новая лексика)")]:
        for k, n in enumerate(names):
            ax.bar(np.arange(3) + k * 0.38, [res[key][n][l]["f1"] for l in LABELS], 0.36, label=n)
        ax.set_xticks(np.arange(3) + 0.19, LABELS)
        ax.set(ylim=(0, 1.05), title=title)
        ax.grid(axis="y", alpha=.3)
    axs[0].set_ylabel("F1")
    axs[0].legend(fontsize=8)
    fig.tight_layout()
    (ROOT / "docs" / "img").mkdir(parents=True, exist_ok=True)
    fig.savefig(ROOT / "docs" / "img" / "model_f1.png", dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, ensure_ascii=False))
