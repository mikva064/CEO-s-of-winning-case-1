"""Приведение «как записали» к единому виду.

Каждая функция чистая: на вход значение ячейки, на выход нормализованное
значение (или None) и признак того, что пришлось исправлять.
"""

import datetime as dt
import re
from dataclasses import dataclass

from app.models import DisposalKind, Sex, UltrasoundResult


class Unparsable(ValueError):
    """Значение не удалось разобрать: строка уходит в отчёт."""


def _key(text: str) -> str:
    """Ключ сравнения: нижний регистр, ё→е, без пробелов и точек."""
    return re.sub(r"[\s.]+", "", text.lower().replace("ё", "е"))


def is_blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() in ("", "-", "—"))


# ---------- Даты ----------

_DATE_FORMATS = [
    (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d"),
    (re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}$"), "%d.%m.%Y"),
    (re.compile(r"^\d{1,2}\.\d{1,2}\.\d{2}$"), "%d.%m.%y"),
    # В файле через «/» всегда день/месяц: первое число бывает > 12, второе — никогда.
    (re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$"), "%d/%m/%Y"),
]


def parse_date(value) -> tuple[dt.date | None, bool]:
    """→ (дата, был ли текстовый формат)."""
    if is_blank(value):
        return None, False
    if isinstance(value, dt.datetime):
        return value.date(), False
    if isinstance(value, dt.date):
        return value, False
    text = str(value).strip()
    for pattern, fmt in _DATE_FORMATS:
        if pattern.match(text):
            try:
                return dt.datetime.strptime(text, fmt).date(), True
            except ValueError as exc:
                raise Unparsable(f"некорректная дата «{text}»") from exc
    raise Unparsable(f"неизвестный формат даты «{text}»")


# ---------- Числа ----------


def parse_float(value) -> tuple[float | None, bool]:
    """→ (число, была ли запятая/текст)."""
    if is_blank(value):
        return None, False
    if isinstance(value, (int, float)):
        return float(value), False
    text = str(value).strip().replace(" ", "").replace(",", ".")
    try:
        return float(text), True
    except ValueError as exc:
        raise Unparsable(f"не число «{value}»") from exc


def parse_int(value) -> int | None:
    number, _ = parse_float(value)
    return int(number) if number is not None else None


# ---------- Идентификаторы ----------

_INZH_RE = re.compile(r"^KZT\d{9}$")


def normalize_inzh(value) -> tuple[str | None, bool]:
    """ИНЖ к виду KZT123456789. Исправляет пробелы, регистр, потерянное «KZ»."""
    if is_blank(value):
        return None, False
    raw = str(value)
    text = re.sub(r"\s+", "", raw).upper()
    if re.fullmatch(r"T\d{9}", text):
        text = "KZ" + text
    if not _INZH_RE.match(text):
        raise Unparsable(f"ИНЖ не по формату «{raw}»")
    return text, text != raw


# ---------- Справочные значения ----------

_SEX = {"телка": Sex.female, "т": Sex.female, "телочка": Sex.female,
        "бычок": Sex.male, "б": Sex.male}


def normalize_sex(value) -> Sex:
    sex = _SEX.get(_key(str(value))) if not is_blank(value) else None
    if sex is None:
        raise Unparsable(f"непонятный пол «{value}»")
    return sex


_BREEDS = {
    "голштинская": "Голштинская",
    "голшт": "Голштинская",
    "голштино-фризская": "Голштино-фризская",
    "черно-пестрая": "Чёрно-пёстрая",
    "ч/п": "Чёрно-пёстрая",
    "черно-пестр": "Чёрно-пёстрая",
    "ангусxголшт": "Помесь ангус × голштинская",
    "помесь(ангус)": "Помесь ангус × голштинская",
    "помесь": "Помесь",
}


def normalize_breed(value) -> tuple[str | None, bool]:
    if is_blank(value):
        return None, False
    raw = str(value).strip()
    breed = _BREEDS.get(_key(raw), raw)
    return breed, breed != raw


_GROUPS = {
    "дойное1": "Дойное 1",
    "дойнаягр1": "Дойное 1",
    "дойн1": "Дойное 1",
    "дойное2": "Дойное 2",
    "дойнаягр2": "Дойное 2",
    "сухостой": "Сухостой",
    "сухостойные": "Сухостой",
    "телки3-6мес": "Тёлки 3-6 мес",
    "телки6-12мес": "Тёлки 6-12 мес",
    "телкислучноговозраста": "Тёлки случного возраста",
    "телятадо3мес": "Телята до 3 мес",
    "родильное": "Родильное отделение",
}


def normalize_group(value) -> tuple[str | None, bool]:
    if is_blank(value):
        return None, False
    raw = str(value).strip()
    group = _GROUPS.get(_key(raw), raw)
    return group, group != raw


_STATUS = {
    "встаде": "in_herd",
    "продан": "sold",
    "продана": "sold",
    "выбракована": "culled",
    "выбракован": "culled",
    "погибла": "dead",
    "погиб": "dead",
    "выбыл": "disposed",
    "выбыла": "disposed",
}


def normalize_status(value) -> str:
    status = _STATUS.get(_key(str(value))) if not is_blank(value) else None
    if status is None:
        raise Unparsable(f"непонятный статус «{value}»")
    return status


_DISPOSAL_KINDS = {
    "продажа": DisposalKind.sale,
    "продажанаплемя": DisposalKind.sale,
    "выбраковка(продажа)": DisposalKind.cull,
    "вынужденнаявыбраковка": DisposalKind.cull,
    "выбраковка": DisposalKind.cull,
    "гибель": DisposalKind.death,
    "падеж": DisposalKind.death,
}


def normalize_disposal_kind(value) -> DisposalKind:
    kind = _DISPOSAL_KINDS.get(_key(str(value))) if not is_blank(value) else None
    if kind is None:
        raise Unparsable(f"непонятный вид выбытия «{value}»")
    return kind


def normalize_ultrasound(value) -> UltrasoundResult | None:
    if is_blank(value):
        return None
    key = _key(str(value))
    if key.startswith("стельн"):
        return UltrasoundResult.pregnant
    if key.startswith("ялов"):
        return UltrasoundResult.open
    raise Unparsable(f"непонятный результат УЗИ «{value}»")


def normalize_yes(value) -> bool | None:
    if is_blank(value):
        return None
    return _key(str(value)) in ("да", "yes", "1", "+", "true")


_VET_RESULTS = {"отр": "отрицательно", "отрицательно": "отрицательно",
                "пол": "положительно", "положительно": "положительно"}


def normalize_vet_result(value) -> tuple[str | None, bool]:
    if is_blank(value):
        return None, False
    raw = str(value).strip()
    result = _VET_RESULTS.get(_key(raw), raw)
    return result, result != raw


def normalize_origin(value) -> str | None:
    if is_blank(value):
        return None
    raw = str(value).strip()
    return "собственное" if _key(raw).startswith("собственн") else raw


# ---------- Быки ----------

_BULL_CODE_RE = re.compile(r"(\d{3}HO\d{5}|KZ-[A-Z]{2}-\d{4})", re.IGNORECASE)


@dataclass
class BullMatch:
    bull_id: int | None
    by_name: bool


class BullResolver:
    """Бык записан то кодом, то кличкой, то обоими, в любом регистре и со скобками."""

    def __init__(self, bulls: list[tuple[int, str, str | None]]):
        self._by_code = {code.upper(): bull_id for bull_id, code, _ in bulls}
        self._by_name = {name.casefold(): bull_id for bull_id, _, name in bulls if name}

    def resolve(self, value) -> BullMatch:
        if is_blank(value):
            return BullMatch(None, False)
        text = str(value).strip()
        code = _BULL_CODE_RE.search(text)
        if code and code.group(1).upper() in self._by_code:
            return BullMatch(self._by_code[code.group(1).upper()], False)
        name = _BULL_CODE_RE.sub("", text).strip(" ()").casefold()
        if name in self._by_name:
            return BullMatch(self._by_name[name], True)
        raise Unparsable(f"бык не найден в справочнике «{text}»")
