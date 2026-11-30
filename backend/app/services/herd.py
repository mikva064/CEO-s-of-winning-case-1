"""Картина по стаду: сводка, неполные истории, «молоко не сдавать», задачи на ближайшие дни."""

import datetime as dt
from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Animal, AnimalStatus, MilkTest, Sex
from app.schemas import (
    AnimalShort,
    GroupSummary,
    HerdSummary,
    IncompleteItem,
    IncompletePage,
    MilkTrend,
    MilkTrendMonth,
    TaskItem,
    WithdrawalItem,
)
from app.services import herd_logic
from app.services.completeness import DataWindow, find_issues
from app.i18n import t

HERD_LOAD = (
    selectinload(Animal.group),
    selectinload(Animal.inseminations),
    selectinload(Animal.calvings),
    selectinload(Animal.milk_tests),
    selectinload(Animal.treatments),
    selectinload(Animal.vet_events),
    selectinload(Animal.movements),
    selectinload(Animal.disposal),
)



def load_animals(db: Session, *, in_herd_only: bool = False, group_id: int | None = None) -> list[Animal]:
    query = select(Animal).options(*HERD_LOAD).order_by(Animal.inv_number)
    if in_herd_only:
        query = query.where(Animal.status == AnimalStatus.in_herd)
    if group_id is not None:
        query = query.where(Animal.group_id == group_id)
    return list(db.scalars(query).all())


def _group_name(animal: Animal) -> str | None:
    return animal.group.name if animal.group else None


def summary(db: Session, as_of: dt.date) -> HerdSummary:
    animals = load_animals(db)
    window = DataWindow.load(db)
    from app.services import passport as passport_service  # здесь, а не наверху: иначе цикл импортов через breeding

    pedigree = passport_service.pedigree_context(db, whole_herd=True)
    in_herd = [a for a in animals if herd_logic.is_in_herd(a)]

    groups: dict[tuple[int | None, str], Counter] = defaultdict(Counter)
    repro: Counter = Counter()
    issue_codes: Counter = Counter()
    incomplete = 0
    withdrawal = 0

    for animal in in_herd:
        key = (animal.group_id, _group_name(animal) or t("herd.no_group"))
        counter = groups[key]
        counter["total"] += 1
        counter["females" if animal.sex == Sex.female else "males"] += 1

        state = herd_logic.repro_state(animal)
        if state != "not_applicable":
            repro[state] += 1
            if state in ("pregnant", "open", "awaiting_check"):
                counter[state] += 1

        # «Неполная история» — только пропуски учёта; родство считается отдельно (это не ошибка записи)
        issues = find_issues(animal, as_of, window)
        if issues:
            incomplete += 1
            counter["incomplete"] += 1
            issue_codes.update({i.code for i in issues})
        issue_codes.update({i.code for i in passport_service.pedigree_issues(animal, *pedigree)})

        if herd_logic.active_withdrawal_until(animal, as_of):
            withdrawal += 1

    by_group = [
        GroupSummary(
            group_id=group_id,
            group_name=name,
            total=c["total"],
            females=c["females"],
            males=c["males"],
            pregnant=c["pregnant"],
            open=c["open"],
            awaiting_check=c["awaiting_check"],
            incomplete=c["incomplete"],
        )
        for (group_id, name), c in sorted(groups.items(), key=lambda kv: kv[0][1])
    ]

    return HerdSummary(
        as_of=as_of,
        total_in_herd=len(in_herd),
        by_status=dict(Counter(a.status.value for a in animals)),
        by_group=by_group,
        repro=dict(repro),
        incomplete_animals=incomplete,
        issues_by_code=dict(issue_codes.most_common()),
        under_milk_withdrawal=withdrawal,
    )


def incomplete(
    db: Session,
    as_of: dt.date,
    *,
    code: str | None,
    group_id: int | None,
    include_disposed: bool,
    limit: int,
    offset: int,
) -> IncompletePage:
    window = DataWindow.load(db)
    from app.services import passport as passport_service  # здесь, а не наверху: иначе цикл импортов через breeding

    pedigree = passport_service.pedigree_context(db, whole_herd=True)
    items = []
    for animal in load_animals(db, in_herd_only=not include_disposed, group_id=group_id):
        issues = find_issues(animal, as_of, window)
        if code in passport_service.PEDIGREE_CODES:
            issues = passport_service.pedigree_issues(animal, *pedigree)
        if code:
            issues = [i for i in issues if i.code == code]
        if issues:
            items.append(
                IncompleteItem(
                    animal=AnimalShort.model_validate(animal),
                    group_name=_group_name(animal),
                    issues=issues,
                )
            )
    # Сначала животные с ошибками, затем с большим числом замечаний
    items.sort(key=lambda it: (-sum(i.severity == "error" for i in it.issues), -len(it.issues)))
    return IncompletePage(as_of=as_of, total=len(items), items=items[offset : offset + limit])


def milk_withdrawal(db: Session, as_of: dt.date) -> list[WithdrawalItem]:
    """Коровы, чьё молоко сейчас нельзя сдавать в общий танк (идёт срок ожидания после лечения)."""
    result = []
    for animal in load_animals(db, in_herd_only=True):
        for tr in animal.treatments:
            until = tr.milk_withdrawal_until
            if until and tr.date <= as_of <= until:
                result.append(
                    WithdrawalItem(
                        animal=AnimalShort.model_validate(animal),
                        group_name=_group_name(animal),
                        diagnosis=tr.diagnosis,
                        drug=tr.drug,
                        treatment_date=tr.date,
                        until=until,
                        days_left=(until - as_of).days,
                    )
                )
    result.sort(key=lambda item: (item.until, item.animal.inv_number))
    return result


def tasks(db: Session, as_of: dt.date, horizon_days: int) -> list[TaskItem]:
    """Что нужно сделать в ближайшие дни: УЗИ, запуск в сухостой, ожидаемые отёлы."""
    horizon = as_of + dt.timedelta(days=horizon_days)
    result: list[TaskItem] = []

    def add(kind: str, due: dt.date, animal: Animal, message: str) -> None:
        result.append(
            TaskItem(
                kind=kind,
                due_date=due,
                overdue=due < as_of,
                animal=AnimalShort.model_validate(animal),
                group_name=_group_name(animal),
                message=message,
            )
        )

    for animal in load_animals(db, in_herd_only=True):
        if animal.sex != Sex.female:
            continue
        insemination = herd_logic.current_insemination(animal)
        if insemination and insemination.ultrasound_result is None:
            due = insemination.date + dt.timedelta(days=herd_logic.PREGNANCY_CHECK_AFTER_DAYS)
            if due <= horizon:
                add("pregnancy_check", due, animal, t("task.pregnancy_check", date=f"{insemination.date:%d.%m.%Y}"))

        expected = herd_logic.expected_calving_date(animal)
        if expected is None or expected < as_of - dt.timedelta(days=14):
            continue
        dry_off = expected - dt.timedelta(days=herd_logic.DRY_PERIOD_DAYS)
        in_dry_group = "сухост" in (_group_name(animal) or "").lower()
        if not in_dry_group and dry_off <= horizon:
            add("dry_off", dry_off, animal, t("task.dry_off", date=f"{expected:%d.%m.%Y}"))
        if expected <= horizon:
            add("expected_calving", expected, animal, t("task.expected_calving"))

    result.sort(key=lambda t: (t.due_date, t.animal.inv_number))
    return result


SCC_HIGH_SHARE_THRESHOLD = 200  # тыс./мл — выше этого проба считается признаком субклинического мастита


def _mean(values: list[float], digits: int) -> float | None:
    return round(sum(values) / len(values), digits) if values else None


def milk_trend(db: Session, as_of: dt.date, months: int | None = None) -> MilkTrend:
    """Средний удой и качество молока по месяцам — по всем контрольным дойкам стада.

    Считается в Python, а не группировкой в SQL: так одинаково работает в SQLite и PostgreSQL,
    а 20–50 тыс. строк контрольных доек читаются за доли секунды.
    """
    rows = db.execute(
        select(MilkTest.date, MilkTest.animal_id, MilkTest.milk_kg, MilkTest.fat_pct, MilkTest.protein_pct, MilkTest.scc_thousand)
        .where(MilkTest.date <= as_of)
    ).all()
    by_month: dict[str, list] = defaultdict(list)
    for row in rows:
        by_month[f"{row.date:%Y-%m}"].append(row)

    result: list[MilkTrendMonth] = []
    if by_month:
        first, last = min(by_month), max(by_month)
        year, month = int(first[:4]), int(first[5:])
        while f"{year:04d}-{month:02d}" <= last:
            key = f"{year:04d}-{month:02d}"
            items = by_month.get(key, [])
            milk = [r.milk_kg for r in items if r.milk_kg is not None and r.milk_kg > 0]
            scc = [r.scc_thousand for r in items if r.scc_thousand is not None]
            result.append(
                MilkTrendMonth(
                    month=key,
                    tests=len(items),
                    cows=len({r.animal_id for r in items}),
                    avg_milk_kg=_mean(milk, 1),
                    avg_fat_pct=_mean([r.fat_pct for r in items if r.fat_pct], 2),
                    avg_protein_pct=_mean([r.protein_pct for r in items if r.protein_pct], 2),
                    lab_tests=len(scc),
                    avg_scc=_mean(scc, 0),
                    high_scc_share=round(100 * sum(v > SCC_HIGH_SHARE_THRESHOLD for v in scc) / len(scc), 1) if scc else None,
                )
            )
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    if months:
        result = result[-months:]
    return MilkTrend(
        as_of=as_of,
        scc_threshold=SCC_HIGH_SHARE_THRESHOLD,
        months=result,
        months_without_lab=[m.month for m in result if m.tests and not m.lab_tests],
        months_without_tests=[m.month for m in result if not m.tests],
    )
