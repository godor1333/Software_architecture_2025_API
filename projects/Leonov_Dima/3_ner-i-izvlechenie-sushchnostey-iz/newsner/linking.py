"""Entity linking: упоминание → каноническая сущность базы знаний; новые сущности кластеризуются (NIL).

Шаги для упоминания:
 0) для фамилии без имени — персона с этой фамилией, уже названная в статье полностью (кореференция);
 1) точное совпадение формы/алиаса из базы знаний;
 2) лемматизация (spaCy) и совпадение с леммой канонического имени;
 3) для персон: фамилия, уже встречавшаяся в статье в полном виде (внутридокументная кореференция);
 4) нечёткое сравнение лемм (difflib, порог 0.88) с сущностями того же типа;
 5) иначе — новая сущность с id «<тип>:new:<лемма>» (одинаковые леммы в разных статьях получат один id).
"""
from __future__ import annotations

import difflib
import re
from functools import lru_cache

from .kb import full_kb
from .ner import Mention

QUOTES = re.compile(r"[«»\"']")


@lru_cache(maxsize=1)
def _nlp():
    import spacy

    return spacy.load("ru_core_news_sm", disable=["parser", "ner"])


def lemma(text: str) -> str:
    text = QUOTES.sub("", text).strip()
    return " ".join(t.lemma_.lower() for t in _nlp()(text) if not t.is_punct)


class EntityLinker:
    def __init__(self, kb: list[dict] | None = None) -> None:
        self.kb = {e["id"]: e for e in (kb or full_kb())}
        self.exact: dict[str, str] = {}
        self.by_lemma: dict[tuple[str, str], str] = {}
        for e in self.kb.values():
            for forms in [e["forms"]] + e.get("aliases", []):
                for f in forms:
                    self.exact[QUOTES.sub("", f).lower()] = e["id"]
            self.by_lemma[(e["type"], lemma(e["name"]))] = e["id"]
        self.new_entities: dict[str, dict] = {}

    def link_document(self, mentions: list[Mention]) -> list[Mention]:
        seen_per: dict[str, str] = {}  # фамилия → id в пределах статьи
        for m in mentions:
            m.entity_id = self.link(m, seen_per)
            if m.type == "PER" and " " in m.text.strip():
                seen_per[lemma(m.text.split()[-1])] = m.entity_id
        return mentions

    def link(self, m: Mention, seen_per: dict[str, str] | None = None) -> str:
        key = QUOTES.sub("", m.text).lower().strip()
        if m.type == "PER" and seen_per and " " not in key:
            # фамилия уже встречалась в статье с именем — это тот же человек, даже если в базе есть однофамилец
            lm = lemma(m.text)
            if lm in seen_per:
                return seen_per[lm]
        if key in self.exact and self.kb[self.exact[key]]["type"] == m.type:
            return self.exact[key]
        lm = lemma(m.text)
        if (m.type, lm) in self.by_lemma:
            return self.by_lemma[(m.type, lm)]
        if m.type == "PER" and seen_per and " " not in lm and lm in seen_per:
            return seen_per[lm]
        cands = [(t, l) for (t, l) in self.by_lemma if t == m.type]
        best = difflib.get_close_matches(lm, [l for _, l in cands], n=1, cutoff=0.88)
        if best:
            return self.by_lemma[(m.type, best[0])]
        nid = f"{m.type}:new:{lm.replace(' ', '_')}"
        self.new_entities.setdefault(nid, {"id": nid, "type": m.type, "name": m.text})
        return nid
