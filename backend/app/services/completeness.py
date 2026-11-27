"""Проверка полноты истории животного.

Каждое правило возвращает понятную специалисту формулировку: что не так
и где искать. Так «пропуски и противоречия видны сразу», а не при проверке.
"""

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Animal, AnimalStatus, Insemination, MilkTest, Sex
from app.schemas import Issue
from app.services.herd_logic import DRY_PERIOD_DAYS, expected_calving_date

PREGNANCY_RESULT_OVERDUE_DAYS = 45
INSEMINATION_WINDOW = (255, 300)  # за сколько дней до отёла ищем осеменение

ISSUE_TITLES = {
    "no_inzh": "Нет ИНЖ",
    "no_birth_date": "Нет даты рождения",
    "no_mother": "Не указана мать",
    "no_father": "Не указан отец",
    "no_origin_number": "Нет номера страны происхождения",
    "no_group": "Не указана группа",
    "status_without_disposal": "Выбыло без акта выбытия",
    "disposal_but_in_herd": "Есть акт выбытия, но числится в стаде",
    "calving_without_insemination": "Отёл без записи об осеменении",
    "calf_weight_missing": "Не указан вес телёнка",
    "pregnancy_result_missing": "Нет результата УЗИ",
    "milk_test_gap": "Пропуск контрольной дойки",
}


@dataclass(frozen=True)
class DataWindow:
    """С какого момента в базе вообще ведутся журналы.

    Раньше этих дат отсутствие записей — не ошибка учёта, а граница данных.
    """

    milk_tests_from: dt.date | None
    inseminations_from: dt.date | None

    @classmethod
    def load(cls, db: Session) -> "DataWindow":
        return cls(
            milk_tests_from=db.scalar(select(func.min(MilkTest.date))),
            inseminations_from=db.scalar(select(func.min(Insemination.date))),
        )


def _issue(code: str, severity: str, detail: str | None = None) -> Issue:
    message = ISSUE_TITLES[code] + (f": {detail}" if detail else "")
    return Issue(code=code, severity=severity, message=message)


def _month_start(d: dt.date) -> dt.date:
    return d.replace(day=1)


def _next_month(d: dt.date) -> dt.date:
    return (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)


def _months_between(start: dt.date, end: dt.date) -> list[dt.date]:
    """Полные календарные месяцы строго после месяца `start` и строго до месяца `end`."""
    months = []
    current = _next_month(_month_start(start))
    while current < _month_start(end):
        months.append(current)
        current = _next_month(current)
    return months


def _origin_issues(animal: Animal) -> list[Issue]:
    origin = (animal.origin or "").lower()
    if "импорт" in origin or animal.origin_country_number:
        return [] if animal.origin_country_number else [_issue("no_origin_number", "warning")]
    if "покупка" in origin:
        return []  # купленный скот: родители на комплексе не известны, это не пропуск
    issues = []
    if animal.mother_id is None:
        issues.append(_issue("no_mother", "error"))
    if animal.father_id is None:
        issues.append(_issue("no_father", "error"))
    return issues


def _status_issues(animal: Animal) -> list[Issue]:
    if animal.status != AnimalStatus.in_herd and animal.disposal is None:
        return [_issue("status_without_disposal", "error")]
    if animal.status == AnimalStatus.in_herd and animal.disposal is not None:
        return [_issue("disposal_but_in_herd", "error", animal.disposal.date.isoformat())]
    if animal.status == AnimalStatus.in_herd and animal.group_id is None:
        return [_issue("no_group", "warning")]
    return []


def _calving_issues(animal: Animal, window: DataWindow) -> list[Issue]:
    issues = []
    earliest, latest = INSEMINATION_WINDOW
    for calving in animal.calvings:
        if calving.calf_weight_kg is None:
            issues.append(_issue("calf_weight_missing", "warning", calving.date.isoformat()))

        conceived_from = calving.date - dt.timedelta(days=latest)
        if animal.arrival_date and animal.arrival_date > conceived_from:
            continue  # стельной пришла на комплекс
        if window.inseminations_from is None or window.inseminations_from > conceived_from:
            continue  # журнал осеменений тогда ещё не вёлся
        conceived_to = calving.date - dt.timedelta(days=earliest)
        if not any(conceived_from <= i.date <= conceived_to for i in animal.inseminations):
            issues.append(
                _issue("calving_without_insemination", "warning", calving.date.isoformat())
            )
    return issues


def _pregnancy_check_issues(animal: Animal, as_of: dt.date) -> list[Issue]:
    issues = []
    inseminations = sorted(animal.inseminations, key=lambda i: i.date)
    for index, ins in enumerate(inseminations):
        if ins.ultrasound_result is not None:
            continue
        next_dates = [i.date for i in inseminations[index + 1 :]] + [
            c.date for c in animal.calvings if c.date > ins.date
        ]
        # Повторное осеменение или отёл косвенно дают ответ — не считаем пропуском.
        if next_dates:
            continue
        if (as_of - ins.date).days >= PREGNANCY_RESULT_OVERDUE_DAYS:
            issues.append(
                _issue("pregnancy_result_missing", "warning", f"осеменение {ins.date.isoformat()}")
            )
    return issues


def _milk_gap_issues(animal: Animal, as_of: dt.date, window: DataWindow) -> list[Issue]:
    if window.milk_tests_from is None or not animal.calvings:
        return []

    calvings = sorted(animal.calvings, key=lambda c: c.date)
    tested_months = {_month_start(t.date) for t in animal.milk_tests}
    stop = min(d for d in (as_of, animal.disposal.date if animal.disposal else None) if d)

    missing: list[dt.date] = []
    for index, calving in enumerate(calvings):
        if index + 1 < len(calvings):
            dry_off = calvings[index + 1].date - dt.timedelta(days=DRY_PERIOD_DAYS)
        else:
            expected = expected_calving_date(animal)
            dry_off = expected - dt.timedelta(days=DRY_PERIOD_DAYS) if expected else None
        end = min(d for d in (stop, dry_off) if d)
        for month in _months_between(calving.date, end):
            if month >= _month_start(window.milk_tests_from) and month not in tested_months:
                missing.append(month)

    if not missing:
        return []
    labels = ", ".join(m.strftime("%m.%Y") for m in missing[-6:])
    if len(missing) > 6:
        labels = f"{len(missing)} мес., последние: {labels}"
    return [_issue("milk_test_gap", "warning", labels)]


def find_issues(animal: Animal, as_of: dt.date, window: DataWindow) -> list[Issue]:
    issues: list[Issue] = []
    if not animal.inzh:
        issues.append(_issue("no_inzh", "error"))
    if animal.birth_date is None:
        issues.append(_issue("no_birth_date", "warning"))
    issues += _origin_issues(animal)
    issues += _status_issues(animal)
    if animal.sex == Sex.female:
        issues += _calving_issues(animal, window)
        issues += _pregnancy_check_issues(animal, as_of)
        issues += _milk_gap_issues(animal, as_of, window)
    return issues
