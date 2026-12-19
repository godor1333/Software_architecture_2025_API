from abc import ABC, abstractmethod
import math
from typing import Dict, List, Tuple
from models import DocumentChunk, RetrievedSource
from rag.embedder import TechEmbeddingEngine


class IRetrievalStrategy(ABC):
    """Паттерн Strategy: интерфейс ранжирования чанков документации."""

    @abstractmethod
    def retrieve(
        self,
        query: str,
        query_vec: List[float],
        chunks: List[DocumentChunk],
        top_k: int,
    ) -> List[RetrievedSource]:
        pass


def _to_source(chunk: DocumentChunk, score: float) -> RetrievedSource:
    return RetrievedSource(
        doc_id=chunk.doc_id,
        doc_title=chunk.doc_title,
        service_name=chunk.service_name,
        section_title=chunk.section_title,
        chunk_index=chunk.chunk_index,
        similarity_score=round(float(score), 4),
        snippet=chunk.text[:320],
    )


class DenseVectorStrategy(IRetrievalStrategy):
    """Плотный векторный поиск по косинусному сходству 384D эмбеддингов."""

    def retrieve(self, query: str, query_vec: List[float], chunks: List[DocumentChunk], top_k: int) -> List[RetrievedSource]:
        scored: List[Tuple[float, DocumentChunk]] = []
        for ch in chunks:
            sim = TechEmbeddingEngine.cosine_similarity(query_vec, ch.vector)
            scored.append((sim, ch))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [_to_source(ch, sc) for sc, ch in scored[:top_k]]


class BM25KeywordStrategy(IRetrievalStrategy):
    """Лексический BM25-поиск по терминам документации (Baseline)."""

    def retrieve(self, query: str, query_vec: List[float], chunks: List[DocumentChunk], top_k: int) -> List[RetrievedSource]:
        if not chunks:
            return []
        q_tokens = TechEmbeddingEngine.tokenize(query)
        doc_tokens = [TechEmbeddingEngine.tokenize(c.text) for c in chunks]
        avg_dl = sum(len(dt) for dt in doc_tokens) / max(1, len(doc_tokens))
        N = len(chunks)

        df: Dict[str, int] = {}
        for dt in doc_tokens:
            for w in set(dt):
                df[w] = df.get(w, 0) + 1

        k1, b = 1.5, 0.75
        scored: List[Tuple[float, DocumentChunk]] = []
        for ch, dt in zip(chunks, doc_tokens):
            tf_map: Dict[str, int] = {}
            for w in dt:
                tf_map[w] = tf_map.get(w, 0) + 1
            score = 0.0
            dl = len(dt)
            for qt in q_tokens:
                if qt not in tf_map:
                    continue
                idf = math.log((N - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5) + 1.0)
                tf = tf_map[qt]
                score += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / max(1.0, avg_dl)))
            norm_score = min(1.0, score / max(1.0, len(q_tokens) * 2.5))
            scored.append((norm_score, ch))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [_to_source(ch, sc) for sc, ch in scored[:top_k]]


class HybridRRFStrategy(IRetrievalStrategy):
    """Гибридный поиск: объединяет векторный и BM25-поиск через Reciprocal Rank Fusion + взвешенный скор."""

    def __init__(self) -> None:
        self._dense = DenseVectorStrategy()
        self._bm25 = BM25KeywordStrategy()

    def retrieve(self, query: str, query_vec: List[float], chunks: List[DocumentChunk], top_k: int) -> List[RetrievedSource]:
        if not chunks:
            return []
        dense_ranked = self._dense.retrieve(query, query_vec, chunks, len(chunks))
        bm25_ranked = self._bm25.retrieve(query, query_vec, chunks, len(chunks))

        dense_scores = {f"{s.doc_id}:{s.chunk_index}": s.similarity_score for s in dense_ranked}
        bm25_scores = {f"{s.doc_id}:{s.chunk_index}": s.similarity_score for s in bm25_ranked}

        rrf_scores: Dict[str, float] = {}
        chunk_map: Dict[str, RetrievedSource] = {}

        for rank, s in enumerate(dense_ranked, start=1):
            key = f"{s.doc_id}:{s.chunk_index}"
            rrf_scores[key] = rrf_scores.get(key, 0.0) + 1.0 / (40 + rank)
            chunk_map[key] = s
        for rank, s in enumerate(bm25_ranked, start=1):
            key = f"{s.doc_id}:{s.chunk_index}"
            rrf_scores[key] = rrf_scores.get(key, 0.0) + 1.0 / (40 + rank)
            chunk_map.setdefault(key, s)

        combined: List[Tuple[float, RetrievedSource]] = []
        for key, src in chunk_map.items():
            d_sc = dense_scores.get(key, 0.0)
            b_sc = bm25_scores.get(key, 0.0)
            # Комбинированный калиброванный скор: сохраняет силу семантики и бустит точные совпадения
            final_sc = 0.78 * d_sc + 0.22 * b_sc + 0.40 * rrf_scores[key]
            src_copy = src.model_copy(update={"similarity_score": round(min(1.0, final_sc), 4)})
            combined.append((src_copy.similarity_score, src_copy))

        combined.sort(key=lambda x: x[0], reverse=True)
        return [s for _, s in combined[:top_k]]
