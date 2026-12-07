"""Детектор выдуманных/редких русских слов.

Сигналы на слово:
  1. pymorphy3 `is_known` — есть ли словоформа в морфословаре (а не угадана);
  2. ipm леммы по НКРЯ (freqrnc2011) — 0 = нет в эталонном частотнике;
  3. частота в Leipzig (web-2019/news-2023/wiki-2021) — слово реально живёт
     в современных корпусах (НКРЯ-2011 устарел: неологизмы, свежий жаргон);
  4. ближайшее частотное слово по расстоянию правок — ловит опечатки.

Классы (type):
  typo      — не в словаре + рядом (правка ≤ TYPO_DIST) есть частотное слово → suggestion;
  invented  — не в словаре, близкого реального слова нет и в Leipzig не встречается (похоже на выдумку LLM);
  rare-term — слово реальное: есть в словаре, либо подтверждено Leipzig (freq ≥ LEIPZIG_RESCUE),
              но очень редкое (проф-жаргон/неологизм) — обычно НЕ трогать;
  compound  — склейка через дефис (артефакт токенизации), проверяются части;
  name      — pymorphy метит как имя собственное (имя/фамилия/гео/орг).

Слово с высокой частотой в Leipzig (≥ LEIPZIG_COMMON) не помечается вообще:
частое современное слово, просто отсутствующее в частотнике 2011 года.

Инструмент ТОЛЬКО помечает и классифицирует. Решение о замене — за humanizer-ru.
"""
from __future__ import annotations

import csv
import gzip
import os
import re
from functools import lru_cache

import pymorphy3

_DATA = os.path.join(os.path.dirname(__file__), "data", "freqrnc2011.csv")
_LEIPZIG_DATA = os.path.join(os.path.dirname(__file__), "data", "leipzig_ru_wordforms.tsv.gz")

# пороги (переопределяются через env RARE_WORDS_* или аргументы tool)
RARE_IPM = float(os.environ.get("RARE_WORDS_RARE_IPM", "0.5"))      # ниже → считаем редким
TYPO_DIST = int(os.environ.get("RARE_WORDS_TYPO_DIST", "2"))        # макс. правок до соседа
NEIGHBOR_IPM = float(os.environ.get("RARE_WORDS_NEIGHBOR_IPM", "5.0"))  # сосед должен быть частотным
MIN_LEN = int(os.environ.get("RARE_WORDS_MIN_LEN", "3"))
LEIPZIG_COMMON = int(os.environ.get("RARE_WORDS_LEIPZIG_COMMON", "100"))  # ≥ → частое современное, не помечаем
LEIPZIG_RESCUE = int(os.environ.get("RARE_WORDS_LEIPZIG_RESCUE", "2"))    # ≥ → слово подтверждено корпусом

_WORD_RE = re.compile(r"[А-Яа-яЁё][А-Яа-яЁё-]*[А-Яа-яЁё]|[А-Яа-яЁё]")
_NAME_TAGS = {"Name", "Surn", "Patr", "Geox", "Orgn"}

_morph = pymorphy3.MorphAnalyzer()


def _load_nkrya():
    """lemma -> суммарный ipm; + индекс частотных лемм по первой букве для поиска соседей."""
    ipm: dict[str, float] = {}
    with open(_DATA, encoding="utf-8") as f:
        r = csv.reader(f, delimiter="\t")
        next(r, None)
        for row in r:
            if len(row) < 3:
                continue
            lemma = row[0].strip().lower()
            try:
                val = float(row[2])
            except ValueError:
                continue
            ipm[lemma] = ipm.get(lemma, 0.0) + val
    index: dict[int, list[tuple[str, float]]] = {}
    for lemma, val in ipm.items():
        if val >= NEIGHBOR_IPM and lemma and lemma[0].isalpha():
            index.setdefault(len(lemma), []).append((lemma, val))
    return ipm, index


_IPM, _INDEX = _load_nkrya()


def _load_leipzig():
    """wordform -> суммарная частота в корпусах Leipzig (web/news/wiki).

    Бандл не обязателен: если файла нет — работаем только по НКРЯ+pymorphy.
    """
    freq: dict[str, int] = {}
    if not os.path.exists(_LEIPZIG_DATA):
        return freq
    with gzip.open(_LEIPZIG_DATA, "rt", encoding="utf-8") as f:
        for line in f:
            w, _, n = line.rstrip("\n").partition("\t")
            if n.isdigit():
                freq[w] = int(n)
    return freq


_LEIPZIG_FREQ = _load_leipzig()


def _bounded_levenshtein(a: str, b: str, cap: int) -> int:
    """Расстояние Левенштейна с ранним выходом, если превышает cap."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        best = i
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            cur.append(v)
            if v < best:
                best = v
        if best > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def _nearest(word: str):
    """Ближайшее частотное слово (lemma, dist, ipm) в пределах TYPO_DIST или None."""
    if not word or not word[0].isalpha():
        return None
    best = None
    for ln in range(len(word) - TYPO_DIST, len(word) + TYPO_DIST + 1):
        for cand, val in _INDEX.get(ln, ()):
            d = _bounded_levenshtein(word, cand, TYPO_DIST)
            if 0 < d <= TYPO_DIST:
                if best is None or (d, -val) < (best[1], -best[2]):
                    best = (cand, d, val)
    return best


def _is_typo(word: str, neighbor, is_known: bool, lfreq: int) -> bool:
    """Опечатка: слова нет в словаре, а рядом частотное слово почти той же длины.
    Расстояние 1 — почти всегда опечатка (массовые опечатки в вебе тоже ловим);
    2 — слабый сигнал: верим, только если слово вообще не встречается в корпусах."""
    if is_known or not neighbor:
        return False
    cand, d, val = neighbor
    if val < NEIGHBOR_IPM:
        return False
    if d == 1:
        return True
    if d == 2 and abs(len(cand) - len(word)) <= 1 and len(word) >= 6:
        return lfreq == 0  # есть в корпусах → скорее реальное редкое слово, а не опечатка
    return False


@lru_cache(maxsize=20000)
def analyze_word(token: str, rare_ipm: float = RARE_IPM):
    """Разбор одного слова. Возвращает dict или None (слово обычное → не помечаем).

    `rare_ipm` входит в сигнатуру (и в ключ кэша), чтобы разные пороги кэшировались
    независимо — без мутации глобала и cache_clear (безопасно при конкурентных вызовах).
    """
    w = token.lower()
    if len(w) < MIN_LEN:
        return None

    parses = _morph.parse(w)
    p = parses[0]
    lemma = p.normal_form
    is_known = any(x.is_known for x in parses)
    grammemes = {g for x in parses for g in (x.tag.grammemes or [])}
    is_name = bool(_NAME_TAGS & grammemes)

    # ipm: максимум по лемме и по самой словоформе (на случай, если форма сама — лемма)
    ipm = max(_IPM.get(lemma, 0.0), _IPM.get(w, 0.0))

    # leipzig: слово реально встречается в больших современных корпусах
    # (частая форма узкая, лемма — надёжнее; для редких форм наоборот)
    lfreq = max(_LEIPZIG_FREQ.get(w, 0), _LEIPZIG_FREQ.get(lemma, 0))

    if ipm >= rare_ipm:
        return None  # не редкое по частотнику — не трогаем (и словарное, и форма-как-лемма)

    neighbor = _nearest(w)

    typo = _is_typo(w, neighbor, is_known, lfreq)

    if "-" in w:
        wtype = "compound"
    elif typo:
        wtype = "typo"
    elif lfreq >= LEIPZIG_COMMON:
        return None  # частое современное слово — НКРЯ-2011 просто устарел
    elif not is_known:
        # подтверждено корпусом → слово реальное, просто редкое (не выдумка)
        wtype = "rare-term" if lfreq >= LEIPZIG_RESCUE else "invented"
    elif is_name:
        wtype = "name"
    else:
        wtype = "rare-term"

    res = {
        "word": token,
        "type": wtype,
        "lemma": lemma,
        "ipm": round(ipm, 2),
        "is_known": is_known,
    }
    if lfreq:
        res["leipzig_freq"] = lfreq
    if wtype == "typo" and neighbor:
        res["suggestion"] = neighbor[0]
        res["edit_distance"] = neighbor[1]
    elif neighbor and neighbor[1] == 1:
        res["near"] = neighbor[0]  # ориентир, но не уверенная замена
    return res


# серьёзность для сортировки вывода
_SEVERITY = {"typo": 0, "invented": 1, "rare-term": 2, "name": 3, "compound": 4}


def check_text(text: str, rare_ipm: float | None = None):
    """Главная функция: текст → отчёт по подозрительным словам (без правок текста)."""
    threshold = RARE_IPM if rare_ipm is None else float(rare_ipm)

    seen: dict[str, dict] = {}
    counts: dict[str, int] = {}
    for m in _WORD_RE.finditer(text):
        tok = m.group(0)
        counts[tok.lower()] = counts.get(tok.lower(), 0) + 1
        if tok.lower() in seen:
            continue
        r = analyze_word(tok, threshold)
        if r:
            seen[tok.lower()] = r

    flagged = []
    for key, r in seen.items():
        r = dict(r)
        r["count"] = counts.get(key, 1)
        flagged.append(r)
    flagged.sort(key=lambda r: (_SEVERITY.get(r["type"], 9), -r["count"], r["ipm"]))

    summary = {t: 0 for t in _SEVERITY}
    for r in flagged:
        summary[r["type"]] = summary.get(r["type"], 0) + 1

    return {
        "flagged_count": len(flagged),
        "by_type": {k: v for k, v in summary.items() if v},
        "rare_ipm_threshold": threshold,
        "flagged": flagged,
        "legend": {
            "typo": "не в словаре, рядом есть частотное слово → см. suggestion; почти наверняка опечатка",
            "invented": "не в словаре, близкого реального слова нет и в современных корпусах (Leipzig) не встречается — вероятная выдумка LLM; проверь вручную",
            "rare-term": "реальное, но очень редкое слово (жаргон/неологизм; leipzig_freq — подтверждение корпусом) — обычно НЕ трогать",
            "name": "вероятное имя собственное — обычно оставить",
            "compound": "склейка через дефис (артефакт токенизации) — оцени целиком",
        },
    }
