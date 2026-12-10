import re
from typing import Dict, List
import networkx as nx
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

SLOT_KEYWORDS: Dict[str, List[str]] = {
    "problem": ["problem", "challenge", "gap", "bottleneck", "issue", "motivation", "проблема", "задача", "трудность"],
    "methodology": ["propose", "method", "architecture", "algorithm", "model", "framework", "train", "предлагается", "метод", "алгоритм", "модель"],
    "key_results": ["achieve", "outperform", "accuracy", "f1", "rouge", "reduce", "improve", "result", "эксперимент", "результат", "точность", "превосходит"],
    "limitations": ["limitation", "future", "cost", "latency", "drawback", "ограничение", "недостаток", "дальнейш"],
}


def split_sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if len(p.strip().split()) >= 5]


def extract_keywords(text: str, top_n: int = 6) -> List[str]:
    tokens = re.findall(r"[a-zа-яё]{4,}", text.lower())
    stop = {"that", "this", "with", "from", "have", "which", "were", "their", "also", "using", "into", "для", "что", "как", "при", "или"}
    freq: Dict[str, int] = {}
    for tok in tokens:
        if tok not in stop:
            freq[tok] = freq.get(tok, 0) + 1
    ranked = sorted(freq.items(), key=lambda x: x[1], reverse=True)
    return [w for w, _ in ranked[:top_n]]


def textrank_scores(sentences: List[str]) -> List[float]:
    """Вычисляет важность предложений методом TextRank (PageRank по графу TF-IDF сходства)."""
    n = len(sentences)
    if n == 0:
        return []
    if n == 1:
        return [1.0]
    vec = TfidfVectorizer()
    mat = vec.fit_transform(sentences)
    sim = cosine_similarity(mat)
    graph = nx.Graph()
    for i in range(n):
        graph.add_node(i)
    for i in range(n):
        for j in range(i + 1, n):
            if sim[i, j] > 0.03:
                graph.add_edge(i, j, weight=float(sim[i, j]))
    if graph.number_of_edges() == 0:
        return [1.0 / n] * n
    pr = nx.pagerank(graph, weight="weight")
    return [pr.get(i, 0.0) for i in range(n)]


def classify_sentence_slot(sentence: str) -> str:
    low = sentence.lower()
    best_slot, best_hits = "methodology", 0
    for slot, kws in SLOT_KEYWORDS.items():
        hits = sum(1 for kw in kws if kw in low)
        if hits > best_hits:
            best_slot, best_hits = slot, hits
    return best_slot
