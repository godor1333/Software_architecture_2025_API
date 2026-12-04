"""Генератор размеченных новостных статей: шаблоны предложений с сущностями в нужном падеже.

Каждая статья: id, заголовок, текст и золотые спаны [start, end, type, entity_id].
Обучающая и тестовая выборки строятся из РАЗНЫХ наборов шаблонов и разных персон —
так проверяется обобщение на новые контексты и новые имена, а не запоминание.
"""
from __future__ import annotations

import random
import re

from .kb import CASES, full_kb

# {X:case} — слот сущности типа X в падеже case
TEMPLATES_A = [
    "{PER:nom} возглавил{a} совет директоров {ORG:gen}.",
    "Акции {ORG:gen} выросли на {N}% после заявления {PER:gen}.",
    "{ORG:nom} откроет новый офис в {LOC:pre} до конца года.",
    "На {EVENT:pre} {PER:nom} рассказал{a} о планах {ORG:gen}.",
    "{PER:nom} провел{a} переговоры с руководством {ORG:gen} в {LOC:pre}.",
    "Представители {ORG:gen} подписали соглашение на {EVENT:pre}.",
    "В {LOC:pre} прошёл {EVENT:nom}, его посетили более {N} тысяч человек.",
    "{ORG:nom} инвестирует {N} млрд рублей в проекты в {LOC:pre}.",
    "По словам {PER:gen}, {ORG:nom} не планирует уходить из {LOC:gen}.",
    "{PER:nom} назначен{a} заместителем руководителя {ORG:gen}.",
    "Делегация из {LOC:gen} прибыла на {EVENT:acc}.",
    "Эксперты {ORG:gen} обсудили с {PER:ins} ситуацию на рынке.",
    "{ORG:nom} и {ORG:nom} объявили о создании совместного предприятия в {LOC:pre}.",
    "Губернатор встретился с {PER:ins} в {LOC:pre}.",
    "{EVENT:nom} в этом году пройдёт в {LOC:pre}.",
    "Интервью с {PER:ins} опубликовано накануне {EVENT:gen}.",
]
TEMPLATES_B = [
    "Сделка между {ORG:ins} и {ORG:ins} может быть закрыта уже в {N} квартале.",
    "{PER:nom} покинул{a} пост в {ORG:pre} спустя {N} лет работы.",
    "Новый завод {ORG:gen} заработает под {LOC:ins} в следующем году.",
    "Организаторы {EVENT:gen} ожидают гостей из {LOC:gen}.",
    "Как сообщил{a} {PER:nom}, переговоры с {ORG:ins} продолжатся в {LOC:pre}.",
    "{ORG:nom} получил разрешение на работу в {LOC:pre}.",
    "Главным событием недели стал {EVENT:nom}.",
    "Партнёрство с {ORG:ins} позволит {PER:dat} расширить бизнес.",
    "Из {LOC:gen} в {LOC:acc} запустят новый поезд, сообщили в {ORG:pre}.",
    "{PER:nom} выступил{a} с докладом на {EVENT:pre} в {LOC:pre}.",
]
FILLER = ["Подробности пока не раскрываются.", "Комментариев не поступало.", "Аналитики оценивают новость нейтрально.",
          "Об этом сообщает пресс-служба.", "Решение вступит в силу в следующем месяце.", "Ранее похожие планы уже обсуждались."]
SLOT = re.compile(r"\{(PER|ORG|LOC|EVENT):(\w+)\}|\{N\}")


def _pick_form(r: random.Random, ent: dict, case: str) -> str:
    k = CASES.index(case)
    variants = [ent["forms"]] + ent.get("aliases", [])
    # для персон после первого упоминания часто пишут только фамилию — это алиас
    return r.choice(variants)[k] if r.random() < 0.35 else ent["forms"][k]


def make_articles(n: int, split: str = "train", seed: int = 0) -> list[dict]:
    r = random.Random(seed)
    kb = full_kb()
    pers = [e for e in kb if e["type"] == "PER"]
    pers = pers[: len(pers) * 2 // 3] if split == "train" else pers[len(pers) * 2 // 3:]  # новые имена в тесте
    by_type = {t: [e for e in kb if e["type"] == t] for t in ("ORG", "LOC", "EVENT")}
    by_type["PER"] = pers
    templates = TEMPLATES_A if split == "train" else TEMPLATES_B
    arts = []
    for i in range(n):
        text, spans = "", []
        for _ in range(r.randint(3, 6)):
            tpl = r.choice(templates)
            slots = list(SLOT.finditer(tpl))
            chosen, used = [], set()
            for m in slots:  # сначала выбираем сущности (разные в пределах предложения), потом согласуем род глагола
                if m.group(0) == "{N}":
                    chosen.append(None)
                    continue
                cand = [e for e in by_type[m.group(1)] if e["id"] not in used] or by_type[m.group(1)]
                ent = r.choice(cand)
                used.add(ent["id"])
                chosen.append(ent)
            per = next((e for e in chosen if e and e["type"] == "PER"), None)
            fem = bool(per and per["name"].split()[-1].endswith("а"))
            tpl = tpl.replace("{a}", "а" if fem else "")
            pos, sent = 0, ""
            for m, ent in zip(SLOT.finditer(tpl), chosen):
                sent += tpl[pos:m.start()]
                if ent is None:
                    sent += str(r.randint(2, 90))
                else:
                    form = _pick_form(r, ent, m.group(2))
                    start = len(text) + len(sent)
                    sent += form
                    spans.append([start, start + len(form), m.group(1), ent["id"]])
                pos = m.end()
            sent += tpl[pos:]
            if sent[0].islower():  # заглавная буква в начале предложения (сдвиг спанов не нужен — длина не меняется)
                sent = sent[0].upper() + sent[1:]
            text += sent + " "
            if r.random() < 0.4:
                text += r.choice(FILLER) + " "
        arts.append({"id": f"{split}-{i:05d}", "title": text.split(".")[0][:80], "text": text.strip(), "spans": spans})
    return arts
