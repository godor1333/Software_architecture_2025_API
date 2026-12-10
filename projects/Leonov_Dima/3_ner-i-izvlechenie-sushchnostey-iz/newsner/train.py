"""Обучение HF-модели NER и сравнение стратегий + оценка entity linking.

HF: токенизатор WordPiece и BertForTokenClassification (4 слоя, d=192) обучаются с нуля на синтетических статьях;
формат сохранения — стандартный save_pretrained, поэтому в HFStrategy можно подставить и любую готовую модель
с Hugging Face Hub (например, ru-BERT, дообученный на NER).
Тест: другие шаблоны предложений и персоны, которых нет ни в обучении, ни в словаре.
Запуск: python -m newsner.train
"""
from __future__ import annotations

import json
import random
import time
from collections import Counter
from pathlib import Path

from .datagen import make_articles
from .kb import full_kb
from .linking import EntityLinker
from .ner import MODELS, TYPES, EnsembleStrategy, GazetteerStrategy, HFStrategy, SpacyStrategy

ROOT = Path(__file__).resolve().parent.parent
LABELS = ["O"] + [f"{p}-{t}" for t in TYPES for p in ("B", "I")]


def known_kb(test_arts):
    test_ids = {s[3] for a in test_arts for s in a["spans"] if s[2] == "PER"}
    return [e for e in full_kb() if e["id"] not in test_ids]


def train_hf(train, epochs=4):
    import torch
    from tokenizers import Tokenizer, models, normalizers, pre_tokenizers, trainers
    from transformers import BertConfig, BertForTokenClassification, PreTrainedTokenizerFast

    torch.manual_seed(0)
    torch.set_num_threads(2)
    tk = Tokenizer(models.WordPiece(unk_token="[UNK]"))
    tk.normalizer = normalizers.NFC()
    tk.pre_tokenizer = pre_tokenizers.BertPreTokenizer()
    tk.train_from_iterator([a["text"] for a in train], trainers.WordPieceTrainer(
        vocab_size=6000, special_tokens=["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"]))
    tok = PreTrainedTokenizerFast(tokenizer_object=tk, unk_token="[UNK]", pad_token="[PAD]", cls_token="[CLS]",
                                  sep_token="[SEP]", mask_token="[MASK]")
    from tokenizers.processors import TemplateProcessing

    tok._tokenizer.post_processor = TemplateProcessing(single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 2), ("[SEP]", 3)])
    cfg = BertConfig(vocab_size=tok.vocab_size, hidden_size=192, num_hidden_layers=4, num_attention_heads=4,
                     intermediate_size=384, max_position_embeddings=512, num_labels=len(LABELS),
                     id2label=dict(enumerate(LABELS)), label2id={l: i for i, l in enumerate(LABELS)})
    model = BertForTokenClassification(cfg)

    def encode(a):
        enc = tok(a["text"], return_offsets_mapping=True, truncation=True, max_length=256)
        labels = []
        for s, e in enc["offset_mapping"]:
            if s == e:
                labels.append(-100)
                continue
            lab = 0
            for ss, se, t, _ in a["spans"]:
                if ss <= s < se:
                    lab = LABELS.index(("B-" if s == ss else "I-") + t)
                    break
            labels.append(lab)
        return enc["input_ids"], labels

    data = [encode(a) for a in train]
    opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=0.01)
    hist = []
    steps = epochs * (len(data) // 16 + 1)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=1e-3, total_steps=steps)
    for ep in range(epochs):
        random.Random(ep).shuffle(data)
        model.train()
        tot, t0 = 0.0, time.time()
        for i in range(0, len(data), 16):
            b = data[i:i + 16]
            L = max(len(x) for x, _ in b)
            ids = torch.tensor([x + [0] * (L - len(x)) for x, _ in b])
            lab = torch.tensor([y + [-100] * (L - len(y)) for _, y in b])
            out = model(input_ids=ids, attention_mask=(ids != 0).long(), labels=lab)
            opt.zero_grad()
            out.loss.backward()
            opt.step()
            sched.step()
            tot += out.loss.item()
        hist.append({"epoch": ep + 1, "loss": tot / (len(data) / 16), "sec": round(time.time() - t0, 1)})
        print(hist[-1], flush=True)
    path = MODELS / "hf_ner"
    model.save_pretrained(path)
    tok.save_pretrained(path)
    return hist, int(sum(p.numel() for p in model.parameters()))


def prf(gold, pred, types=TYPES):
    res = {}
    for t in types + ["micro"]:
        g = {x for x in gold if t == "micro" or x[2] == t}
        p = {x for x in pred if t == "micro" or x[2] == t}
        tp = len(g & p)
        pr, rc = tp / max(1, len(p)), tp / max(1, len(g))
        res[t] = {"precision": round(pr, 4), "recall": round(rc, 4), "f1": round(2 * pr * rc / max(1e-9, pr + rc), 4), "support": len(g)}
    return res


def evaluate(strategy, arts):
    gold, pred = set(), set()
    for a in arts:
        gold |= {(a["id"], s, e, t) for s, e, t, _ in a["spans"]}
        pred |= {(a["id"], m.start, m.end, m.type) for m in strategy.extract(a["text"])}
    gold = {(f"{i}:{s}:{e}", None, t) for i, s, e, t in gold}
    pred = {(f"{i}:{s}:{e}", None, t) for i, s, e, t in pred}
    return prf(gold, pred)


def evaluate_linking(arts, kb):
    from .ner import Mention

    linker = EntityLinker(kb)
    known_ids = {e["id"] for e in kb}
    ok_known = n_known = 0
    clusters: dict[str, Counter] = {}
    for a in arts:
        ms = [Mention(s, e, t, a["text"][s:e], "gold") for s, e, t, _ in a["spans"]]
        linker.link_document(ms)
        for m, (_, _, _, gid) in zip(ms, a["spans"]):
            if gid in known_ids:
                n_known += 1
                ok_known += m.entity_id == gid
            else:
                clusters.setdefault(gid, Counter())[m.entity_id] += 1
    purity = sum(c.most_common(1)[0][1] for c in clusters.values()) / max(1, sum(sum(c.values()) for c in clusters.values()))
    return {"known_accuracy": round(ok_known / max(1, n_known), 4), "known_mentions": n_known,
            "new_entities_gold": len(clusters), "new_entities_predicted": len({k for c in clusters.values() for k in c}),
            "new_cluster_purity": round(purity, 4)}


def main(retrain: bool = True):
    train = make_articles(1800, "train", seed=1)
    test = make_articles(300, "test", seed=2)
    if retrain or not (MODELS / "hf_ner" / "config.json").exists():
        hist, params = train_hf(train)
    else:
        prev = json.loads((MODELS / "metrics.json").read_text())
        hist, params = prev["hf_history"], prev["hf_params"]
    kb = known_kb(test)
    gaz, spacy_s, hf = GazetteerStrategy(kb), SpacyStrategy(), HFStrategy()
    out = {"train_articles": len(train), "test_articles": len(test), "test_mentions": sum(len(a["spans"]) for a in test),
           "hf_params": params, "hf_history": hist, "ner": {}}
    for name, s in [("spaCy ru_core_news_sm (baseline)", spacy_s), ("словарь (gazetteer)", gaz), ("HF BERT", hf),
                    ("ансамбль: словарь + HF BERT", EnsembleStrategy([gaz, hf])),
                    ("ансамбль: словарь + spaCy", EnsembleStrategy([gaz, spacy_s]))]:
        t0 = time.time()
        out["ner"][name] = evaluate(s, test)
        out["ner"][name]["ms_per_article"] = round((time.time() - t0) * 1000 / len(test), 1)
        print(name, out["ner"][name]["micro"], flush=True)
    out["linking"] = evaluate_linking(test, kb)
    (MODELS / "metrics.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    _plot(out)
    return out


def _plot(out):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    names = list(out["ner"])
    fig, ax = plt.subplots(figsize=(10, 4))
    w = 0.2
    for k, t in enumerate(TYPES + ["micro"]):
        ax.bar(np.arange(len(names)) + (k - 2) * w * 0.8, [out["ner"][n][t]["f1"] for n in names], w * 0.8, label=t)
    ax.set_xticks(range(len(names)), [n.replace(" (", "\n(").replace(": ", ":\n") for n in names], fontsize=8)
    ax.set(ylabel="F1", title="NER на тесте: F1 по типам сущностей", ylim=(0, 1.05))
    ax.legend(ncol=5, fontsize=8)
    ax.grid(axis="y", alpha=.3)
    fig.tight_layout()
    (ROOT / "docs" / "img").mkdir(parents=True, exist_ok=True)
    fig.savefig(ROOT / "docs" / "img" / "ner_f1.png", dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    import sys

    print(json.dumps(main(retrain="--eval-only" not in sys.argv), indent=2, ensure_ascii=False)[:3000])
