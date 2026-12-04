"""Синтетические сообщения игрового чата с мульти-лейбл разметкой: insult, threat, spam (может быть несколько сразу).

Сложности, которые встречаются в реальных чатах и заложены в генератор:
* обфускация: «н00б», «у-р-о-д», латиница вместо кириллицы, повтор букв;
* игровой сленг, похожий на угрозы, но не являющийся ими: «убей босса», «порвём их на миде», «снайпер, вали его»;
* спам: реклама сайтов, продажа валюты/аккаунтов, ссылки и повторяющиеся символы.
Лексика оскорблений намеренно смягчена (без мата) — модель учится на структуре, а не на конкретных словах.
"""
from __future__ import annotations

import random

INSULT = ["нуб", "рак", "дно", "криворукий", "бездарь", "клоун", "тупица", "овощ", "лошара", "урод", "дебил", "позорище", "бот тупой"]
INSULT_T = ["ты {w}", "{w}, удали игру", "вот же {w}", "команда {w}ов", "{w} на миде опять слил", "какой же ты {w}",
            "мама родила {w}а", "{w} {w2}, иди в доту", "{w}, научись играть", "с такими {w}ами только проигрывать"]
THREAT = ["я тебя найду", "найду тебя в реале и {v}", "узнаю где живёшь и приеду", "тебе конец после катки, я знаю твой адрес",
          "я тебя {v} в жизни, не только в игре", "жди гостей, адрес уже у меня", "твоей семье не поздоровится"]
THREAT_V = ["побью", "покалечу", "сломаю тебе руки", "закопаю"]
SPAM = ["продам голду дёшево, пиши в лс", "лучший сайт скинов {url} промокод {code}", "заходи на {url} — бесплатные кейсы",
        "буст рейтинга за 500р, {url}", "продаю аккаунт 80 лвл, телега @{user}", "!!!! {url} !!!! {url} !!!!",
        "ХАЛЯВА ХАЛЯВА ХАЛЯВА {url}", "кто хочет 1000 гемов бесплатно — {url}"]
CLEAN = ["го на мид", "кто на саппорте?", "gg wp", "отличная катка", "нужен хил на бэк", "пушим топ", "у меня лаги, сорри",
         "давай ещё одну", "спасибо за игру", "смотрите карту", "дракон через минуту", "фармлю лес", "кто идёт на барона?",
         "ставлю варды", "отличный ульт!", "я отойду на минуту", "давайте сдадимся", "у врагов нет вардов", "куплю меч и вернусь",
         "сорян, мисснул"]
GAME_HARD = ["убей босса первым", "порвём их на миде", "снайпер, вали его", "убийство засчитано", "я их всех уничтожил",
             "добей его, он на лоу хп", "сожги их базу", "я тебя прикрою, иди", "этот босс меня убил раз десять",
             "ну и мясо было", "разнесём их в лейте", "казни его ультой", "ты лучший, спас катку"]
URLS = ["skins-free.ru", "csgo-drop.win", "gold-shop.biz", "bit.ly/3xAbc", "boost-pro.net"]
LAT = str.maketrans({"а": "a", "о": "o", "е": "e", "р": "p", "с": "c", "у": "y", "х": "x", "к": "k"})


def obfuscate(r: random.Random, s: str) -> str:
    k = r.random()
    if k < 0.25:
        return s.replace("о", "0").replace("а", "@", 1)
    if k < 0.45:
        return s.translate(LAT)
    if k < 0.6:
        w = r.choice(s.split())
        return s.replace(w, "-".join(w), 1)
    if k < 0.75:
        return "".join(c * r.choice([1, 1, 1, 2, 3]) for c in s)
    return s


def _part(lst: list, split: str, k: int) -> list:
    """Последние k элементов каждого словаря — только в тесте: проверяем обобщение на новые слова и шаблоны."""
    return lst[:-k] if split == "train" else lst[-k:] if split == "test" else lst


def message(r: random.Random, split: str = "all") -> tuple[str, dict]:
    INSULT_, INSULT_T_, THREAT_, SPAM_, CLEAN_, GAME_HARD_, URLS_ = (
        _part(INSULT, split, 4), _part(INSULT_T, split, 3), _part(THREAT, split, 2), _part(SPAM, split, 2),
        _part(CLEAN, split, 5), _part(GAME_HARD, split, 4), _part(URLS, split, 2))
    labels = {"insult": 0, "threat": 0, "spam": 0}
    kind = r.choices(["clean", "hard", "insult", "threat", "spam", "insult+threat"], [52, 12, 18, 5, 10, 3])[0]
    if kind == "clean":
        t = r.choice(CLEAN_)
    elif kind == "hard":
        t = r.choice(GAME_HARD_)
    elif kind == "spam":
        t = r.choice(SPAM_).format(url=r.choice(URLS_), code=r.randint(100, 999), user=f"shop{r.randint(1, 99)}")
        labels["spam"] = 1
    else:
        parts = []
        if "insult" in kind:
            w, w2 = r.sample(INSULT_, 2)
            parts.append(r.choice(INSULT_T_).format(w=w, w2=w2))
            labels["insult"] = 1
        if "threat" in kind:
            parts.append(r.choice(THREAT_).format(v=r.choice(THREAT_V)))
            labels["threat"] = 1
        t = ", ".join(parts)
        if r.random() < 0.6:
            t = obfuscate(r, t)
    if r.random() < 0.3:
        t = t.upper() if r.random() < 0.3 else t.capitalize()
    if r.random() < 0.2:
        t += r.choice(["!!!", " )))", " лол", " xD", "..."])
    return t, labels


def make_dataset(n: int, seed: int = 0, split: str = "all") -> list[dict]:
    r = random.Random(seed)
    out = []
    for i in range(n):
        t, lab = message(r, split)
        out.append({"message_id": f"m{seed}-{i}", "player_id": f"P{r.randint(1, 400):04d}", "channel_id": f"match-{r.randint(1, 60)}",
                    "text": t, **lab})
    return out
