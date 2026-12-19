import hashlib
import re
from typing import Dict, Optional, Set, Tuple
from config import settings
from models import RawPaperInput


class PaperDeduplicator:
    """Двухуровневая дедупликация научных статей: точный SHA-256 + near-duplicate Jaccard по шинглам."""

    def __init__(self, similarity_threshold: float = settings.near_duplicate_threshold) -> None:
        self.threshold = similarity_threshold
        self._hash_to_id: Dict[str, str] = {}
        self._shingles_by_id: Dict[str, Set[str]] = {}

    @staticmethod
    def normalize_text(text: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[^a-zа-яё0-9\s]", " ", text.lower())).strip()

    @classmethod
    def compute_hash(cls, title: str, abstract: str) -> str:
        norm = cls.normalize_text(f"{title} {abstract}")
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]

    @classmethod
    def _word_shingles(cls, text: str, k: int = 3) -> Set[str]:
        words = cls.normalize_text(text).split()
        if len(words) < k:
            return set(words)
        return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}

    def check_and_register(self, paper: RawPaperInput) -> Tuple[str, Optional[str]]:
        """Возвращает (content_hash, duplicate_of_paper_id | None)."""
        content_hash = self.compute_hash(paper.title, paper.abstract)
        if content_hash in self._hash_to_id:
            return content_hash, self._hash_to_id[content_hash]

        shingles = self._word_shingles(f"{paper.title} {paper.abstract}")
        for existing_id, existing_shingles in self._shingles_by_id.items():
            if not shingles or not existing_shingles:
                continue
            inter = len(shingles & existing_shingles)
            union = len(shingles | existing_shingles)
            jaccard = inter / union if union > 0 else 0.0
            if jaccard >= self.threshold:
                return content_hash, existing_id

        self._hash_to_id[content_hash] = paper.paper_id
        self._shingles_by_id[paper.paper_id] = shingles
        return content_hash, None
