#!/usr/bin/env python3
"""MCP-сервер rare-words: находит в русском тексте выдуманные/опечатанные/крайне редкие слова.

Дополняет skill humanizer-ru. Инструмент НЕ правит текст — только помечает и классифицирует;
решение о замене остаётся за humanizer-ru (чтобы не терять настоящий проф-жаргон).

Запуск как MCP (stdio): python server.py
Тест из консоли:            python server.py "текст для проверки"
                            echo "текст" | python server.py -
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from detector import check_text  # noqa: E402


def _cli() -> int:
    if sys.argv[1] == "-":
        text = sys.stdin.read()
    else:
        text = " ".join(sys.argv[1:])
    print(json.dumps(check_text(text), ensure_ascii=False, indent=2))
    return 0


if len(sys.argv) > 1:
    # консольный режим для отладки — без поднятия MCP
    raise SystemExit(_cli())


from mcp.server import MCPServer  # noqa: E402

mcp = MCPServer("rare-words")


@mcp.tool()
def check_rare_words(text: str, rare_ipm: float = 0.5) -> dict:
    """Проверить русский текст на выдуманные/опечатанные/крайне редкие слова.

    Возвращает список помеченных слов с классом (typo | invented | rare-term | name |
    compound), леммой, частотой по НКРЯ (ipm), частотой в современных корпусах
    Leipzig (leipzig_freq, если слово там встречается) и — для опечаток —
    предложением замены (suggestion). Текст НЕ изменяется: это вход для
    humanizer-ru, который сам решает, что заменить, а что оставить
    (проф-жаргон rare-term обычно оставляют).

    Сигналы: морфословарь pymorphy3, частотник НКРЯ-2011 и корпуса Leipzig
    (web-2019/news-2023/wiki-2021). Частые современные слова не помечаются;
    подтверждённое корпусом неизвестное слово — rare-term, а не invented.

    Args:
        text: проверяемый русский текст.
        rare_ipm: порог редкости по НКРЯ (ipm). Ниже — слово считается редким.
                  0.5 по умолчанию; поднять (напр. 2.0) — строже, больше пометок.
    """
    return check_text(text, rare_ipm=rare_ipm)


if __name__ == "__main__":
    mcp.run(transport="stdio")
