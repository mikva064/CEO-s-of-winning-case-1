"""Номера коров, продиктованные по частям.

На ферме номер говорят не «тысяча три», а «десять-ноль-три», «один-ноль-ноль-восемь», «девятнадцать-
четырнадцать». Распознавание речи записывает это по-разному: «10-03», «10, 0, 1», «1.008», «19-14»,
иногда словами «десять ноль три». Здесь всё это собирается в один номер (1003, 1001, 1008, 1914)
до того, как текст увидит модель: номер — самое важное в записи, его нельзя оставлять на догадку.

Числа с дробной частью («удой 28,5») и обычные числа («32 литра») не трогаются.
"""

import re

_UNITS = {
    "ноль": 0, "нуль": 0, "один": 1, "одна": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5,
    "шесть": 6, "семь": 7, "восемь": 8, "девять": 9,
    "нөл": 0, "бір": 1, "екі": 2, "үш": 3, "төрт": 4, "бес": 5, "алты": 6, "жеті": 7, "сегіз": 8, "тоғыз": 9,
}
_TEENS = {
    "десять": 10, "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13, "четырнадцать": 14,
    "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18, "девятнадцать": 19,
}
_TENS = {
    "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70,
    "восемьдесят": 80, "девяносто": 90,
    "он": 10, "жиырма": 20, "отыз": 30, "қырық": 40, "елу": 50, "алпыс": 60, "жетпіс": 70, "сексен": 80, "тоқсан": 90,
}
_ZERO_WORDS = {"ноль", "нуль", "нөл"}
_WORD = r"(?:" + "|".join(sorted({**_UNITS, **_TEENS, **_TENS}, key=len, reverse=True)) + r")"

# «десять ноль три», «один ноль ноль восемь» — подряд идущие числительные (через пробел, запятую или дефис)
_WORD_RUN = re.compile(rf"(?<![\w-]){_WORD}(?:[\s,–-]+{_WORD})+(?![\w-])", re.IGNORECASE)
# «10-03», «19-14», «1-0-0-8»: группы по 1–2 цифры через дефис
_HYPHEN_RUN = re.compile(r"(?<![\d.,-])\d{1,2}(?:\s?[-–]\s?\d{1,2}){1,3}(?![\d.,]?\d)")
# «10, 0, 1», «10 0 3»: группы по 1–2 цифры, среди которых есть «0» — признак диктовки по цифрам
_SPACED_RUN = re.compile(r"(?<![\d.,])\d{1,2}(?:,?\s+\d{1,2}){1,3}(?![\d.,]?\d)")
# «1.008», «1 008»: распознавание поставило разделитель тысяч
_THOUSANDS = re.compile(r"(?<![\d.,])(\d{1,2})[.\s ](\d{3})(?![\d.,]?\d)")


def _words_to_parts(run: str) -> list[int]:
    """«двадцать восемь ноль три» → [28, 0, 3]: десятки с единицами складываются, остальное — по частям."""
    parts: list[int] = []
    pending_tens: int | None = None
    for word in re.split(r"[\s,–-]+", run.casefold()):
        if word in _TENS:
            if pending_tens is not None:
                parts.append(pending_tens)
            pending_tens = _TENS[word]
        elif word in _UNITS and pending_tens is not None and _UNITS[word] != 0:
            parts.append(pending_tens + _UNITS[word])
            pending_tens = None
        else:
            if pending_tens is not None:
                parts.append(pending_tens)
                pending_tens = None
            parts.append(_UNITS.get(word, _TEENS.get(word, 0)))
    if pending_tens is not None:
        parts.append(pending_tens)
    return parts


def _joined(parts: list[str]) -> str | None:
    number = "".join(parts)
    return number if 3 <= len(number) <= 5 and not number.startswith("0") else None


def normalize(text: str) -> str:
    def words(match: re.Match) -> str:
        run = match.group(0)
        if not _ZERO_WORDS & set(re.split(r"[\s,–-]+", run.casefold())):
            return run  # без «ноль» это обычное число словами («тридцать два») — его поймёт модель
        return _joined([str(p) for p in _words_to_parts(run)]) or run

    def hyphens(match: re.Match) -> str:
        return _joined(re.findall(r"\d+", match.group(0))) or match.group(0)

    def spaced(match: re.Match) -> str:
        groups = re.findall(r"\d+", match.group(0))
        if not any(g.startswith("0") for g in groups[1:]):
            return match.group(0)  # «28, 5» — это 28,5 кг, а не номер
        return _joined(groups) or match.group(0)

    text = _WORD_RUN.sub(words, text)
    text = _HYPHEN_RUN.sub(hyphens, text)
    text = _SPACED_RUN.sub(spaced, text)
    return _THOUSANDS.sub(lambda m: m.group(1) + m.group(2), text)
