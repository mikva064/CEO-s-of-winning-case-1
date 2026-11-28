"""Зоотехнические расчёты по одному животному.

Все функции работают с уже загруженным объектом `Animal` и его журналами
и не ходят в базу: так их легко тестировать и применять сразу ко всему стаду.
"""

import datetime as dt
from statistics import mean

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Animal,
    AnimalStatus,
    Calving,
    Insemination,
    MilkTest,
    Movement,
    Sex,
    Treatment,
    UltrasoundResult,
)

GESTATION_DAYS = 283
DRY_PERIOD_DAYS = 60
PREGNANCY_CHECK_AFTER_DAYS = 30
LACTATION_STANDARD_DAYS = 305


def data_as_of(db: Session) -> dt.date:
    """Дата актуальности данных: последняя дата событий в базе.

    Для исторической выгрузки «сегодня» дало бы ложные пропуски,
    поэтому по умолчанию отчёты строятся на последнюю известную дату.
    Дату можно закрепить настройкой AS_OF_DATE (для демо).
    """
    if settings.as_of_date is not None:
        return settings.as_of_date
    latest = [
        db.scalar(select(func.max(model.date)))
        for model in (MilkTest, Insemination, Calving, Treatment, Movement)
    ]
    known = [d for d in latest if d is not None]
    return min(max(known), dt.date.today()) if known else dt.date.today()


def _by_date(items):
    return sorted(items, key=lambda item: item.date)


def current_insemination(animal: Animal) -> Insemination | None:
    """Последнее осеменение после последнего отёла (текущий цикл)."""
    if animal.sex != Sex.female or not animal.inseminations:
        return None
    last_calving = _by_date(animal.calvings)[-1].date if animal.calvings else None
    latest = _by_date(animal.inseminations)[-1]
    if last_calving is not None and latest.date <= last_calving:
        return None
    return latest


def repro_state(animal: Animal) -> str:
    if animal.sex != Sex.female or animal.status != AnimalStatus.in_herd:
        return "not_applicable"
    insemination = current_insemination(animal)
    if insemination is None:
        return "not_inseminated"
    if insemination.ultrasound_result == UltrasoundResult.pregnant:
        return "pregnant"
    if insemination.ultrasound_result == UltrasoundResult.open:
        return "open"
    return "awaiting_check"


def expected_calving_date(animal: Animal) -> dt.date | None:
    insemination = current_insemination(animal)
    if insemination and insemination.ultrasound_result == UltrasoundResult.pregnant:
        return insemination.date + dt.timedelta(days=GESTATION_DAYS)
    return None


def active_withdrawal_until(animal: Animal, as_of: dt.date) -> dt.date | None:
    """До какой даты молоко этой коровы нельзя сдавать (если срок ожидания идёт сейчас)."""
    active = [
        t.milk_withdrawal_until
        for t in animal.treatments
        if t.milk_withdrawal_until and t.date <= as_of <= t.milk_withdrawal_until
    ]
    return max(active) if active else None


def is_in_herd(animal: Animal) -> bool:
    return animal.status == AnimalStatus.in_herd


# ---------- Лактации ----------


def _round(value: float | None, digits: int = 1) -> float | None:
    return round(value, digits) if value is not None else None


def _avg(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return _round(mean(present), 2) if present else None


def _estimate_305(tests: list[MilkTest], start: dt.date | None) -> float | None:
    """Удой за 305 дней методом трапеций по контрольным дойкам."""
    points = []
    for t in tests:
        if t.milk_kg is None:
            continue
        day = t.dim if t.dim is not None else ((t.date - start).days if start else None)
        if day is not None and 0 <= day <= LACTATION_STANDARD_DAYS:
            points.append((day, t.milk_kg))
    if len(points) < 2:
        return None
    points.sort()
    total = points[0][0] * points[0][1]  # от отёла до первой дойки — по первому замеру
    for (d1, m1), (d2, m2) in zip(points, points[1:]):
        total += (d2 - d1) * (m1 + m2) / 2
    return _round(total, 0)


def lactations(animal: Animal) -> list[dict]:
    # Двойня записывается двумя отёлами в один день — это одна лактация
    calvings = list({c.date: c for c in _by_date(animal.calvings)}.values())
    tests = _by_date(animal.milk_tests)
    periods: list[tuple[int | None, dt.date | None, dt.date | None]] = []

    if calvings and tests and tests[0].date < calvings[0].date:
        periods.append((None, None, calvings[0].date))
    for index, calving in enumerate(calvings):
        end = calvings[index + 1].date if index + 1 < len(calvings) else None
        periods.append((calving.lactation_number or index + 1, calving.date, end))
    if not calvings and tests:
        periods.append((None, None, None))

    result = []
    for number, start, end in periods:
        in_period = [
            t for t in tests if (start is None or t.date >= start) and (end is None or t.date < end)
        ]
        milk = [t.milk_kg for t in in_period if t.milk_kg is not None]
        result.append(
            {
                "number": number,
                "start_date": start,
                "end_date": end,
                "tests_count": len(in_period),
                "peak_milk_kg": max(milk) if milk else None,
                "avg_milk_kg": _avg(milk),
                "avg_fat_pct": _avg([t.fat_pct for t in in_period]),
                "avg_protein_pct": _avg([t.protein_pct for t in in_period]),
                "avg_scc_thousand": _avg([t.scc_thousand for t in in_period]),
                "yield_305_kg": _estimate_305(in_period, start),
                "tests": in_period,
            }
        )
    return result
