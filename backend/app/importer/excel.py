"""Чтение книги Excel: находит листы и колонки по названию, а не по позиции.

Если служба переставит колонки или переименует «Инв. №» в «Инв.№», импорт не сломается.
"""

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import openpyxl

from app.i18n import t


def _key(text) -> str:
    return re.sub(r"[\s.,()%№/]+", "", str(text).lower().replace("ё", "е"))


@dataclass(frozen=True)
class SheetSpec:
    title: str
    columns: dict[str, tuple[str, ...]]  # поле → возможные заголовки
    required: tuple[str, ...]


SHEETS: dict[str, SheetSpec] = {
    "bulls": SheetSpec(
        "Быки",
        {"code": ("Код",), "name": ("Кличка",), "breed": ("Порода",),
         "supplier": ("Поставщик",), "country": ("Страна",)},
        ("code",),
    ),
    "registry": SheetSpec(
        "Реестр",
        {"inv": ("Инв. №",), "inzh": ("ИНЖ",), "name": ("Кличка",), "sex": ("Пол",),
         "breed": ("Порода",), "birth": ("Дата рождения",), "mother": ("Мать",),
         "father": ("Отец",), "origin": ("Происхождение",),
         "origin_number": ("Номер страны происхождения",), "arrival": ("Дата поступления",),
         "group": ("Группа",), "status": ("Статус",), "note": ("Примечание",)},
        ("inv", "sex"),
    ),
    "calvings": SheetSpec(
        "Отёлы",
        {"date": ("Дата отёла", "Дата"), "inv": ("Инв. № коровы", "Инв. №"),
         "lactation": ("№ лактации",), "ease": ("Ход отёла",), "calf_sex": ("Пол телёнка",),
         "calf_weight": ("Вес телёнка, кг", "Вес телёнка"), "calf_inv": ("Инв. № телёнка",),
         "note": ("Примечание",)},
        ("date", "inv"),
    ),
    "disposals": SheetSpec(
        "Выбытие",
        {"date": ("Дата",), "inzh": ("ИНЖ",), "inv": ("Инв. №",), "kind": ("Вид выбытия",),
         "reason": ("Причина",), "weight": ("Живой вес, кг", "Живой вес"), "act": ("Акт №",)},
        ("date", "kind"),
    ),
    "inseminations": SheetSpec(
        "Осеменения",
        {"date": ("Дата",), "inv": ("Инв. №",), "bull": ("Бык",),
         "sexed": ("Семя с заданным полом",), "technician": ("Техник",),
         "method": ("Как выявили готовность",), "us_date": ("Дата УЗИ",),
         "us_result": ("Результат УЗИ",)},
        ("date", "inv"),
    ),
    "milk_tests": SheetSpec(
        "Контрольные дойки",
        {"inv": ("Animal ID", "Инв. №"), "date": ("Test date", "Дата"),
         "milk": ("Milk (kg)", "Удой, кг"), "fat": ("Fat (%)", "Жир, %"),
         "protein": ("Protein (%)", "Белок, %"), "scc": ("SCC (x1000/ml)", "СК, тыс./мл"),
         "dim": ("DIM", "День лактации")},
        ("inv", "date"),
    ),
    "treatments": SheetSpec(
        "Ветжурнал",
        {"date": ("Дата",), "animal": ("Животное",), "diagnosis": ("Диагноз",),
         "drug": ("Препарат",), "dose": ("Доза",), "route": ("Способ введения",),
         "course": ("Курс, дн.", "Курс"), "withdrawal": ("Ожидание по молоку, дн.",),
         "vet": ("Ветврач",)},
        ("date", "animal", "diagnosis"),
    ),
    "vet_events": SheetSpec(
        "Ветмероприятия",
        {"date": ("Дата",), "inzh": ("ИНЖ",), "event": ("Мероприятие",),
         "product": ("Препарат / метод",), "batch": ("Серия",), "result": ("Результат",)},
        ("date", "inzh", "event"),
    ),
    "movements": SheetSpec(
        "Перемещения",
        {"date": ("Дата",), "inv": ("Инв. №",), "from": ("Откуда",), "to": ("Куда",),
         "reason": ("Основание",)},
        ("date", "inv"),
    ),
}


@dataclass
class Row:
    number: int  # номер строки в Excel, для отчёта
    values: dict

    def __getitem__(self, field: str):
        return self.values.get(field)


class WorkbookError(ValueError):
    pass


def read_workbook(source: str | Path | bytes | BinaryIO) -> tuple[dict[str, list[Row]], list[str]]:
    """→ ({ключ листа: строки}, [ошибки структуры])."""
    if isinstance(source, bytes):
        source = io.BytesIO(source)
    try:
        workbook = openpyxl.load_workbook(source, read_only=True, data_only=True)
    except Exception as exc:  # повреждённый файл или не Excel
        raise WorkbookError(t("import.bad_file", error=exc)) from exc

    by_title = {_key(ws.title): ws for ws in workbook.worksheets}
    result: dict[str, list[Row]] = {}
    errors: list[str] = []

    for sheet_key, spec in SHEETS.items():
        ws = by_title.get(_key(spec.title))
        if ws is None:
            errors.append(t("import.no_sheet", sheet=spec.title))
            result[sheet_key] = []
            continue

        rows = ws.iter_rows(values_only=True)
        header = next(rows, None) or ()
        positions = {_key(h): i for i, h in enumerate(header) if h is not None}
        columns: dict[str, int] = {}
        for field, aliases in spec.columns.items():
            for alias in aliases:
                if _key(alias) in positions:
                    columns[field] = positions[_key(alias)]
                    break
        missing = [spec.columns[f][0] for f in spec.required if f not in columns]
        if missing:
            errors.append(t("import.no_columns", sheet=spec.title, columns=", ".join(missing)))
            result[sheet_key] = []
            continue

        parsed = []
        for number, values in enumerate(rows, start=2):
            if not any(v is not None for v in values):
                continue
            parsed.append(
                Row(number, {f: values[i] if i < len(values) else None for f, i in columns.items()})
            )
        result[sheet_key] = parsed

    workbook.close()
    return result, errors
