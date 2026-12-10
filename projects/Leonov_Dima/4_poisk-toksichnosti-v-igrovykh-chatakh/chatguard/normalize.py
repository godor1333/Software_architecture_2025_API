"""Нормализация текста против обфускации: латиница→кириллица, цифры→буквы, «у-р-о-д» → «урод», «нууууб» → «нуб»."""
from __future__ import annotations

import re

LAT2CYR = str.maketrans({"a": "а", "o": "о", "e": "е", "p": "р", "c": "с", "y": "у", "x": "х", "k": "к", "0": "о", "@": "а",
                         "3": "з", "4": "ч", "6": "б"})
URL = re.compile(r"\b(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?\b")
SPLIT_WORD = re.compile(r"\b(?:\w-){2,}\w\b")
REPEAT = re.compile(r"(\w)\1{2,}")


def normalize(text: str) -> str:
    t = text.lower()
    t = URL.sub(" url ", t)
    t = SPLIT_WORD.sub(lambda m: m.group(0).replace("-", ""), t)
    t = "".join(w.translate(LAT2CYR) if w != "url" and re.search("[а-яё]", w.translate(LAT2CYR)) else w for w in re.split(r"(\s+)", t))
    t = REPEAT.sub(r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def urls(text: str) -> list[str]:
    return URL.findall(text.lower())
