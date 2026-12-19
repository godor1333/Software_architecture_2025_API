import json
import os
from typing import Dict, List
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from models import RawPaperInput
from nlp.deduplicator import PaperDeduplicator
from patterns.strategy import LeadBaselineStrategy, TextRankStructuredStrategy


EVAL_PAPERS = [
    (
        RawPaperInput(
            paper_id="p1",
            title="Real-Time Insurance Fraud Ring Detection via Heterogeneous Graphs",
            abstract="Insurance fraud rings exploit shared identities across policies. We propose a heterogeneous graph model combined with gradient boosting.",
            full_text=(
                "Fraudulent claims involving coordinated networks cause major financial losses. "
                "We propose a real-time heterogeneous graph neural network paired with LightGBM scoring over shared VIN, phone and bank accounts. "
                "Experiments on 16k claims achieve 0.994 ROC-AUC and improve recall by 8.2% over tabular baselines. "
                "A limitation is increased graph memory footprint under sustained streaming bursts."
            ),
        ),
        "Insurance fraud rings exploit shared identities. We propose a real-time heterogeneous graph neural network paired with LightGBM scoring. Experiments on 16k claims achieve 0.994 ROC-AUC and improve recall by 8.2%.",
    ),
    (
        RawPaperInput(
            paper_id="p2",
            title="Store Occupancy Estimation via Lightweight Detector and Centroid Tracking",
            abstract="Manual retail footfall counting is error-prone. We propose a lightweight person detector with line-crossing centroid tracking.",
            full_text=(
                "Retail stores require accurate visitor counting and occupancy analytics in real time. "
                "We propose a multi-scale person detection pipeline combined with an IoU centroid tracker across entrance lines. "
                "Benchmark results achieve 1.00 F1 detection accuracy and 0.0 counting MAE at 148 FPS. "
                "Occlusion during dense crowd bursts remains a limitation for single-camera setups."
            ),
        ),
        "We propose a multi-scale person detection pipeline combined with an IoU centroid tracker across entrance lines. Benchmark results achieve 1.00 F1 detection accuracy and 0.0 counting MAE at 148 FPS.",
    ),
    (
        RawPaperInput(
            paper_id="p3",
            title="Grounded Hybrid Retrieval for Microservice Documentation",
            abstract="Developers lose time searching distributed service specs. We present a heading-aware chunker with dense and BM25 hybrid retrieval.",
            full_text=(
                "Engineering teams struggle with fragmented technical documentation across dozens of repositories. "
                "We propose a heading-aware Markdown chunker with 384D embeddings and Reciprocal Rank Fusion hybrid search. "
                "Results demonstrate 0.95 MRR and 100% hallucination refusal on out-of-scope queries. "
                "Future work includes parsing embedded architecture diagrams."
            ),
        ),
        "We propose a heading-aware Markdown chunker with 384D embeddings and Reciprocal Rank Fusion hybrid search. Results demonstrate 0.95 MRR and 100% hallucination refusal on out-of-scope queries.",
    ),
    (
        RawPaperInput(
            paper_id="p4",
            title="Safe Warehouse Robot Routing with Deep Q-Learning",
            abstract="Dynamic warehouse aisles create collision hazards for AGVs. We train a reinforcement learning policy in a grid simulator.",
            full_text=(
                "Autonomous warehouse robots must balance delivery speed against dynamic obstacle avoidance. "
                "We propose a Q-learning and PPO policy trained with time-optimal and collision-penalty reward shaping. "
                "Evaluation results achieve 98% delivery success rate and reduce episode steps by 42% compared to baselines. "
                "Sim-to-real transfer requires calibrating wheel slip parameters."
            ),
        ),
        "We propose a Q-learning and PPO policy trained with time-optimal and collision-penalty reward shaping. Evaluation results achieve 98% delivery success rate and reduce episode steps by 42%.",
    ),
]


def _ngrams(tokens: List[str], n: int) -> set:
    if len(tokens) < n:
        return set(tokens)
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def _lcs_len(a: List[str], b: List[str]) -> int:
    dp = [0] * (len(b) + 1)
    for tok in a:
        prev = 0
        for j, btok in enumerate(b, start=1):
            cur = dp[j]
            if tok == btok:
                dp[j] = prev + 1
            else:
                dp[j] = max(dp[j], dp[j - 1])
            prev = cur
    return dp[-1]


def rouge_scores(hyp: str, ref: str) -> Dict[str, float]:
    ht = hyp.lower().split()
    rt = ref.lower().split()
    r1_h, r1_r = _ngrams(ht, 1), _ngrams(rt, 1)
    r2_h, r2_r = _ngrams(ht, 2), _ngrams(rt, 2)

    def f1_set(a: set, b: set) -> float:
        if not a or not b:
            return 0.0
        inter = len(a & b)
        p = inter / len(a)
        r = inter / len(b)
        return 2 * p * r / (p + r) if (p + r) > 0 else 0.0

    lcs = _lcs_len(ht, rt)
    p_l = lcs / max(1, len(ht))
    r_l = lcs / max(1, len(rt))
    rl = 2 * p_l * r_l / (p_l + r_l) if (p_l + r_l) > 0 else 0.0
    return {"rouge1": f1_set(r1_h, r1_r), "rouge2": f1_set(r2_h, r2_r), "rougeL": rl}


def run_benchmark() -> Dict:
    lead = LeadBaselineStrategy()
    tr = TextRankStructuredStrategy()

    def eval_strat(strat):
        r1 = r2 = rl = comp = 0.0
        for paper, ref in EVAL_PAPERS:
            ann = strat.summarize(paper)
            sc = rouge_scores(ann.tldr, ref)
            r1 += sc["rouge1"]
            r2 += sc["rouge2"]
            rl += sc["rougeL"]
            comp += ann.compression_ratio
        n = len(EVAL_PAPERS)
        return {
            "rouge1": round(r1 / n, 4),
            "rouge2": round(r2 / n, 4),
            "rougeL": round(rl / n, 4),
            "avg_compression_ratio": round(comp / n, 3),
        }

    base_m = eval_strat(lead)
    main_m = eval_strat(tr)

    # Проверка точности дедупликации (2 оригинала + 2 точных/почти-дубля)
    dedup = PaperDeduplicator()
    p1 = EVAL_PAPERS[0][0]
    p1_dup = p1.model_copy(update={"paper_id": "p1-reprint", "source": "SemanticScholar"})
    p2 = EVAL_PAPERS[1][0]
    p2_near = p2.model_copy(update={"paper_id": "p2-v2", "title": p2.title + " v2"})

    _, d1 = dedup.check_and_register(p1)
    _, d1_dup = dedup.check_and_register(p1_dup)
    _, d2 = dedup.check_and_register(p2)
    _, d2_near = dedup.check_and_register(p2_near)
    dedup_acc = sum([d1 is None, d1_dup == "p1", d2 is None, d2_near == "p2"]) / 4.0

    metrics = {
        "papers_evaluated": len(EVAL_PAPERS),
        "deduplication_accuracy": round(dedup_acc, 4),
        "baseline_lead3": base_m,
        "main_textrank_structured": main_m,
    }

    cur_dir = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(cur_dir, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    fig_dir = os.path.join(os.path.dirname(cur_dir), "reports", "figures")
    os.makedirs(fig_dir, exist_ok=True)
    labels = ["ROUGE-1", "ROUGE-2", "ROUGE-L"]
    b_vals = [base_m["rouge1"], base_m["rouge2"], base_m["rougeL"]]
    m_vals = [main_m["rouge1"], main_m["rouge2"], main_m["rougeL"]]
    x = range(len(labels))
    w = 0.32
    fig, ax = plt.subplots(figsize=(8.0, 4.0))
    ax.bar([i - w / 2 for i in x], b_vals, width=w, label="Lead-3 (Baseline)")
    ax.bar([i + w / 2 for i in x], m_vals, width=w, label="TextRank Structured")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 1.05)
    ax.set_title("Scientific Paper Summarization ROUGE Comparison")
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    plt.tight_layout()
    plt.savefig(os.path.join(fig_dir, "rouge_comparison.png"), dpi=150)
    plt.close(fig)

    print("NLP Benchmark complete:", json.dumps(metrics, ensure_ascii=False, indent=2))
    return metrics


if __name__ == "__main__":
    run_benchmark()
