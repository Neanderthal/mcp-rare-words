# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

MCP-сервер `rare-words`: помечает в русском тексте выдуманные LLM слова, невидимые
опечатки и крайне редкую лексику. Детектор **только классифицирует**, текст не правит —
решение о замене за вызывающей стороной (обычно skill `humanizer-ru`). Мотивация —
`README.md` и `docs/why.md`.

## Команды

```bash
.venv/bin/pip install -r requirements.txt       # установка
.venv/bin/python server.py "текст для проверки"  # отладка из консоли (без MCP)
echo "текст" | .venv/bin/python server.py -       # то же из stdin
.venv/bin/python server.py                        # запуск как MCP (stdio)
.venv/bin/ruff check .                            # линтер
.venv/bin/python build_leipzig.py <каталог> [MIN_FREQ]  # пересборка бандла Leipzig
```

Тестов в репозитории нет. Python 3.14 в `.venv`.

## Правила

- Архитектура и логика классификации — `.claude/rules/architecture.md`
- Проектный skill `.claude/skills/rare-words/` — как применять `check_rare_words`
  к русскому тексту (политика по классам, место в паре humanizer → humanizer-ru).

## Важное

- Пороги детектора задаются env `RARE_WORDS_*` (см. `detector.py` и таблицу в README).
- `data/` под лицензиями своих источников (НКРЯ, Leipzig CC BY), код — MIT.
  Не менять условия в README без причины.
- Тексты для пользователя — на нормальном литературном русском, прогонять через
  skill `humanizer` + `humanizer-ru`.
