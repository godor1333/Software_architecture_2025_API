import hashlib
import re
from typing import Dict, List, Set
import numpy as np

TECH_SYNONYMS: Dict[str, List[str]] = {
    "auth": ["аутентификация", "авторизация", "jwt", "токен", "oauth2", "bearer", "заголовок"],
    "аутентификация": ["auth", "jwt", "токен", "oauth2", "bearer"],
    "авторизация": ["auth", "jwt", "токен", "bearer", "authorization"],
    "jwt": ["токен", "auth", "аутентификация", "подпись", "rs256"],
    "токен": ["jwt", "bearer", "ttl", "auth", "авторизация"],
    "живет": ["ttl", "срок", "действия", "минут"],
    "kafka": ["кафка", "брокер", "топик", "consumer", "dlq", "стриминг"],
    "кафка": ["kafka", "брокер", "топик", "consumer", "dlq"],
    "dlq": ["dead", "letter", "ошибка", "ретрай", "retry"],
    "retry": ["повтор", "backoff", "таймаут", "dlq", "сбоев"],
    "postgres": ["postgresql", "pgvector", "база", "таблица", "sql", "hnsw"],
    "pgvector": ["вектор", "индекс", "hnsw", "cosine", "postgres"],
    "redis": ["кэш", "cache", "ttl", "сессия"],
    "кэш": ["redis", "cache", "ttl"],
    "docker": ["контейнер", "compose", "порт", "образ"],
    "minio": ["s3", "бакет", "файл", "хранилище"],
    "deploy": ["деплой", "kubernetes", "k8s", "helm", "rollout"],
    "деплой": ["deploy", "kubernetes", "k8s", "helm"],
    "rate": ["лимит", "ограничение", "throttling", "429"],
    "лимит": ["rate", "throttling", "429", "квота"],
    "повтор": ["retry", "идемпотентность", "idempotency"],
    "повторов": ["retry", "идемпотентность", "idempotency"],
}

STOP_WORDS: Set[str] = {
    "как", "что", "где", "какой", "какая", "какие", "для", "или", "при", "под",
    "над", "без", "про", "это", "все", "его", "она", "они", "так", "уже",
    "сколько", "нужен", "the", "and", "for", "with", "that", "this", "from",
}


class TechEmbeddingEngine:
    """Генератор 384-мерных L2-нормализованных эмбеддингов (Signed Feature Hashing + RU/EN stems)."""

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    @staticmethod
    def tokenize(text: str) -> List[str]:
        raw = re.findall(r"[a-zа-яё0-9_\-\.]+", text.lower())
        return [t for t in raw if len(t) >= 2 and t not in STOP_WORDS]

    def _expand_tokens(self, tokens: List[str]) -> List[str]:
        expanded = list(tokens)
        seen: Set[str] = set(tokens)
        for tok in tokens:
            for syn in TECH_SYNONYMS.get(tok, []):
                if syn not in seen:
                    expanded.append(syn)
                    seen.add(syn)
            # Добавляем основу слова (prefix stem) для морфологической инвариантности
            if len(tok) >= 5:
                stem = tok[:5]
                if stem not in seen:
                    expanded.append(stem)
                    seen.add(stem)
        return expanded

    def _hash_add(self, vec: np.ndarray, key: str, weight: float) -> None:
        digest = hashlib.md5(key.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "little") % self.dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    def embed(self, text: str) -> List[float]:
        vec = np.zeros(self.dim, dtype=np.float32)
        base_tokens = self.tokenize(text)
        tokens = self._expand_tokens(base_tokens)

        for tok in tokens:
            weight = 1.5 if tok in base_tokens else 0.75
            self._hash_add(vec, f"tok:{tok}", weight)

        for i in range(len(base_tokens) - 1):
            self._hash_add(vec, f"bg:{base_tokens[i]}_{base_tokens[i+1]}", 1.1)

        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec.tolist()

    @staticmethod
    def cosine_similarity(a: List[float], b: List[float]) -> float:
        va = np.asarray(a, dtype=np.float32)
        vb = np.asarray(b, dtype=np.float32)
        denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
        return float(np.dot(va, vb) / denom) if denom > 0 else 0.0
