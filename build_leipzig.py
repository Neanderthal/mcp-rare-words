#!/usr/bin/env python3
"""Собрать компактный бандл словоформ из корпусов Leipzig (web/news/wiki).

Объединяет `*-words.txt` нескольких корпусов, оставляет только кириллические формы
с суммарной частотой >= MIN_FREQ (отсекает шумовые hapax: опечатки, OCR, латиница),
пишет gzip-tsv `data/leipzig_ru_wordforms.tsv.gz` (word\tfreq).

Запуск (одноразовый, данные корпусов нужны только для сборки):
    python build_leipzig.py <каталог-с-корпусами> [MIN_FREQ]
Каталог должен содержать подпапки <corpus>/<corpus>-words.txt.
"""
from __future__ import annotations

import glob
import gzip
import os
import re
import sys

OUT = os.path.join(os.path.dirname(__file__), "data", "leipzig_ru_wordforms.tsv.gz")
MIN_FREQ_DEFAULT = 2

_CYR = re.compile(r"[а-яё][а-яё-]*")


def build(src_dir: str, min_freq: int) -> None:
    files = sorted(glob.glob(os.path.join(src_dir, "*", "*-words.txt")))
    if not files:
        sys.exit(f"не найдено *-words.txt в {src_dir}")
    merged: dict[str, int] = {}
    for fp in files:
        print(f"  читаю {os.path.basename(fp)}", file=sys.stderr)
        with open(fp, encoding="utf-8") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) < 3:
                    continue
                try:
                    n = int(p[2])
                except ValueError:
                    continue
                w = p[1].lower().strip("﻿").strip()
                if not w or not _CYR.fullmatch(w):
                    continue
                merged[w] = merged.get(w, 0) + n

    kept = [(w, n) for w, n in merged.items() if n >= min_freq]
    kept.sort(key=lambda x: (-x[1], x[0]))
    with gzip.open(OUT, "wt", encoding="utf-8") as out:
        for w, n in kept:
            out.write(f"{w}\t{n}\n")
    print(f"корпусов: {len(files)}  форм всего: {len(merged)}  "
          f"сохранено (freq>={min_freq}): {len(kept)} -> {OUT}", file=sys.stderr)
    print(f"размер: {os.path.getsize(OUT) / 1048576:.1f} МБ", file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    build(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else MIN_FREQ_DEFAULT)
