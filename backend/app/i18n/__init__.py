"""Языки интерфейса: русский и казахский.

Язык запроса выбирается так (первое подходящее):
1. параметр `?lang=kk` / `?lang=ru` — удобно для ссылок и Swagger;
2. заголовок `Accept-Language` (браузер телефона, фронтенд);
3. по умолчанию — русский.

Переводится всё, что сервер формулирует сам: ошибки, замечания, выводы аналитики,
рекомендации, PDF паспорта и страница проверки. Данные хозяйства (клички, названия
групп, диагнозы, препараты) хранятся как внесены и не переводятся.
"""

from __future__ import annotations

from contextvars import ContextVar, Token

from app.i18n.messages import MESSAGES, UNITS

SUPPORTED = ("ru", "kk")
DEFAULT = "ru"

_ALIASES = {"ru": "ru", "kk": "kk", "kz": "kk", "kaz": "kk", "rus": "ru"}
_current: ContextVar[str] = ContextVar("lang", default=DEFAULT)


def lang() -> str:
    return _current.get()


def set_lang(value: str) -> Token:
    return _current.set(value if value in SUPPORTED else DEFAULT)


def reset(token: Token) -> None:
    _current.reset(token)


def normalize(value: str | None) -> str | None:
    if not value:
        return None
    base = value.strip().lower().replace("_", "-").split("-")[0]
    return _ALIASES.get(base)


def parse_accept_language(header: str | None) -> str | None:
    """`kk-KZ,kk;q=0.9,ru;q=0.8` → `kk`: первый поддерживаемый язык с наибольшим q."""
    if not header:
        return None
    ranked = []
    for index, part in enumerate(header.split(",")):
        tag, _, params = part.strip().partition(";")
        quality = 1.0
        if params.strip().startswith("q="):
            try:
                quality = float(params.strip()[2:])
            except ValueError:
                quality = 0.0
        code = normalize(tag)
        if code and quality > 0:
            ranked.append((-quality, index, code))
    return min(ranked)[2] if ranked else None


def resolve(query: str | None, header: str | None) -> str:
    return normalize(query) or parse_accept_language(header) or DEFAULT


def t(key: str, **params) -> str:
    """Фраза на языке текущего запроса. Нет перевода — берём русскую."""
    entry = MESSAGES[key]
    template = entry[1] if lang() == "kk" and entry[1] else entry[0]
    return template.format(**params) if params else template


def count(n: int, unit: str) -> str:
    """«3 дня» / «3 күн». В казахском после числа существительное не меняется."""
    ru_forms, kk_word = UNITS[unit]
    if lang() == "kk":
        return f"{n} {kk_word}"
    one, few, many = ru_forms
    m = abs(n)
    if m % 10 == 1 and m % 100 != 11:
        word = one
    elif 2 <= m % 10 <= 4 and not 12 <= m % 100 <= 14:
        word = few
    else:
        word = many
    return f"{n} {word}"


def times(n: int) -> str:
    """«в 4 раза» / «4 есе»."""
    return t("fmt.times", n=n) if lang() == "kk" else f"в {count(n, 'time')}"
