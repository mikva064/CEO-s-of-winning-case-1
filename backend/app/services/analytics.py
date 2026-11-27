"""Аналитика для руководителя и зоотехника: где ферма теряет стельности и молоко.

Три отчёта:

* `reproduction` — результативность осеменений в разрезах (техник, бык, способ
  выявления охоты, семя, номер осеменения, тёлки/коровы, болезни перед осеменением,
  сезон, день после отёла) и ключевые показатели воспроизводства;
* `repeat_breeders` — коровы в стаде с несколькими неудачными осеменениями подряд;
* `mastitis_risk` — ранний риск мастита по соматическим клеткам контрольной дойки.

Каждое «плохое» значение подтверждается доверительным интервалом,
чтобы случайные колебания на малых числах не выдавались за проблему.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import mean, median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Animal, Bull, Calving, Insemination, MilkTest, Sex, Treatment, UltrasoundResult
from app.schemas import (
    AnalyticsOverview,
    AnimalShort,
    Breakdown,
    Insight,
    MastitisEvidence,
    MastitisRiskItem,
    MastitisRiskReport,
    RateRow,
    RepeatBreederItem,
    RepeatBreedersReport,
    ReproductionOverall,
    ReproductionReport,
)
from app.services.herd import load_animals

# ---------- Пороги ----------

DISEASE_WINDOW_DAYS = 60  # болезнь «перед осеменением» — за столько дней до него
HEIFER_MAX_AGE_DAYS = 900  # без отёлов и моложе 30 мес. — тёлка
LONG_DAYS_OPEN = 150  # сервис-период длиннее — проблема
MIN_ROWS_FOR_FLAG = 30  # меньше проверенных осеменений — выводов не делаем

SCC_SUBCLINICAL = 200  # тыс./мл — граница субклинического мастита
SCC_HIGH = 400
MASTITIS_HORIZON_DAYS = 45  # «мастит в ближайшее время» — в течение стольких дней после дойки
RECENT_TEST_DAYS = 45  # учитываем только свежие дойки
UNDER_TREATMENT_DAYS = 21  # мастит лечили недавно — корова уже под наблюдением ветврача

REPEAT_CULL_FAILURES = 5
REPEAT_CULL_DAYS_OPEN = 250

BREAKDOWN_TITLES = {
    "category": "Тёлки и коровы",
    "service_number": "Номер осеменения в цикле",
    "recent_disease": f"Болезнь за {DISEASE_WINDOW_DAYS} дней до осеменения",
    "days_in_milk": "День после отёла",
    "technician": "Техник осеменения",
    "bull": "Бык",
    "detection_method": "Выявление охоты",
    "semen": "Семя",
    "season": "Сезон",
}

NO_DISEASE = "не болела"
UTERINE = "болезни матки, задержание последа"
METABOLIC = "кетоз и другие болезни обмена"
MASTITIS = "мастит"
HOOVES = "копыта и конечности"
OTHER_DISEASE = "другие болезни"

_DISEASE_KEYWORDS = (
    (UTERINE, ("эндометрит", "метрит", "послед", "киста", "гинеколог", "вагинит")),
    (METABOLIC, ("кетоз", "ацидоз", "гипокальц", "парез", "смещение сычуга")),
    (MASTITIS, ("мастит",)),
    (HOOVES, ("пододерм", "ламинит", "мортелларо", "язва подошвы", "хромот", "копыт", "артрит")),
)
_DISEASE_PRIORITY = [name for name, _ in _DISEASE_KEYWORDS] + [OTHER_DISEASE]

SEASONS = {12: "зима", 1: "зима", 2: "зима", 3: "весна", 4: "весна", 5: "весна",
           6: "лето", 7: "лето", 8: "лето", 9: "осень", 10: "осень", 11: "осень"}

# Повторное осеменение: через сколько дней после предыдущего
RETURN_NORMAL = "18–24 дня (норма)"
RETURN_MISSED = "36–48 дней (пропущена одна охота)"
RETURN_INTERVALS = (
    ("до 18 дней", 0, 17),
    (RETURN_NORMAL, 18, 24),
    ("25–35 дней (сбой цикла)", 25, 35),
    (RETURN_MISSED, 36, 48),
    ("больше 48 дней", 49, 10**6),
)


def disease_group(diagnosis: str) -> str:
    text = diagnosis.lower()
    for name, keywords in _DISEASE_KEYWORDS:
        if any(k in text for k in keywords):
            return name
    return OTHER_DISEASE


def is_mastitis(diagnosis: str) -> bool:
    return "мастит" in diagnosis.lower()


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% доверительный интервал для доли (Уилсон) — честнее обычного на малых n."""
    if n == 0:
        return 0.0, 1.0
    p = successes / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return center - half, center + half


def plural(n: int, one: str, few: str, many: str) -> str:
    """«1 день», «3 дня», «7 дней»."""
    n = abs(n)
    if n % 10 == 1 and n % 100 != 11:
        word = one
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        word = few
    else:
        word = many
    return f"{n} {word}"


def _days(n: int) -> str:
    return plural(n, "день", "дня", "дней")


def _pct(value: float | None) -> float | None:
    return round(value * 100, 1) if value is not None else None


def _share(part: int, total: int) -> float | None:
    return _pct(part / total) if total else None


# ---------- Данные для воспроизводства ----------


@dataclass
class _Service:
    """Одно осеменение со всем, что нужно для разрезов."""

    animal_id: int
    date: dt.date
    result: UltrasoundResult | None
    technician: str | None
    detection_method: str | None
    sexed: bool | None
    bull: str
    cycle_start: dt.date | None  # последний отёл до осеменения
    number_in_cycle: int
    parity: int | None  # сколько отёлов было; None — неизвестно
    disease: str


@dataclass
class _ReproData:
    services: list[_Service] = field(default_factory=list)
    calvings: dict[int, list[dt.date]] = field(default_factory=dict)


def _bull_label(bull: Bull | None, raw: str | None) -> str:
    if bull is None:
        return raw or "не указан"
    return f"{bull.name} ({bull.code})" if bull.name else bull.code


def _parity(calvings: list[Calving], before: dt.date) -> int:
    """Номер последней лактации до даты (с учётом отёлов до начала учёта)."""
    prior = [c for c in calvings if c.date < before]
    if not prior:
        return 0
    counted = len({c.date for c in prior})
    recorded = max((c.lactation_number or 0) for c in prior)
    return max(counted, recorded)


def _load_repro(db: Session, as_of: dt.date) -> _ReproData:
    bulls = {b.id: b for b in db.scalars(select(Bull))}
    births = dict(db.execute(select(Animal.id, Animal.birth_date)).all())

    calvings: dict[int, list[Calving]] = defaultdict(list)
    for c in db.scalars(select(Calving).order_by(Calving.date)):
        calvings[c.animal_id].append(c)

    diseases: dict[int, list[tuple[dt.date, str]]] = defaultdict(list)
    for animal_id, date, diagnosis in db.execute(
        select(Treatment.animal_id, Treatment.date, Treatment.diagnosis)
    ):
        diseases[animal_id].append((date, disease_group(diagnosis)))

    data = _ReproData(
        calvings={aid: sorted({c.date for c in cs}) for aid, cs in calvings.items()}
    )
    rows = db.scalars(
        select(Insemination)
        .where(Insemination.date <= as_of)
        .order_by(Insemination.animal_id, Insemination.date, Insemination.id)
    )
    previous: tuple[int, dt.date | None] | None = None
    number = 0
    for ins in rows:
        dates = data.calvings.get(ins.animal_id, [])
        cycle_start = max((d for d in dates if d < ins.date), default=None)
        key = (ins.animal_id, cycle_start)
        number = number + 1 if key == previous else 1
        previous = key

        parity: int | None = _parity(calvings.get(ins.animal_id, []), ins.date)
        if parity == 0:
            birth = births.get(ins.animal_id)
            # Нет отёлов в учёте: тёлка, если молодая; взрослая корова без истории — неизвестно
            if birth is None or (ins.date - birth).days > HEIFER_MAX_AGE_DAYS:
                parity = None

        recent = {
            group
            for date, group in diseases.get(ins.animal_id, [])
            if 0 <= (ins.date - date).days <= DISEASE_WINDOW_DAYS
        }
        disease = next((g for g in _DISEASE_PRIORITY if g in recent), NO_DISEASE)

        data.services.append(
            _Service(
                animal_id=ins.animal_id,
                date=ins.date,
                result=ins.ultrasound_result,
                technician=ins.technician,
                detection_method=ins.detection_method,
                sexed=ins.sexed_semen,
                bull=_bull_label(bulls.get(ins.bull_id), ins.bull_raw),
                cycle_start=cycle_start,
                number_in_cycle=number,
                parity=parity,
                disease=disease,
            )
        )
    return data


def _category(s: _Service) -> str | None:
    if s.parity is None:
        return None
    if s.parity == 0:
        return "тёлки"
    if s.parity == 1:
        return "коровы, 1-я лактация"
    if s.parity == 2:
        return "коровы, 2-я лактация"
    return "коровы, 3-я лактация и старше"


def _dim_bucket(s: _Service) -> str | None:
    if s.cycle_start is None:
        return None
    days = (s.date - s.cycle_start).days
    if days < 60:
        return "до 60 дней"
    if days < 90:
        return "60–89 дней"
    if days < 150:
        return "90–149 дней"
    return "150 дней и больше"


_DIMENSIONS = {
    "category": _category,
    "service_number": lambda s: f"{s.number_in_cycle}-е" if s.number_in_cycle < 4 else "4-е и далее",
    "recent_disease": lambda s: s.disease,
    "days_in_milk": _dim_bucket,
    "technician": lambda s: s.technician or "не указан",
    "bull": lambda s: s.bull,
    "detection_method": lambda s: s.detection_method or "не указан",
    "semen": lambda s: "сексированное" if s.sexed else "обычное",
    "season": lambda s: SEASONS[s.date.month],
}

# Порядок строк для «естественных» разрезов; остальные — по числу осеменений
_ORDER = {
    "category": ["тёлки", "коровы, 1-я лактация", "коровы, 2-я лактация", "коровы, 3-я лактация и старше"],
    "service_number": ["1-е", "2-е", "3-е", "4-е и далее"],
    "recent_disease": [NO_DISEASE, *_DISEASE_PRIORITY],
    "days_in_milk": ["до 60 дней", "60–89 дней", "90–149 дней", "150 дней и больше"],
    "season": ["зима", "весна", "лето", "осень"],
}


def _rate_row(value: str, services: list[_Service], overall: float | None) -> RateRow:
    checked = [s for s in services if s.result is not None]
    pregnant = sum(s.result == UltrasoundResult.pregnant for s in checked)
    rate = pregnant / len(checked) if checked else None
    low, high = wilson(pregnant, len(checked))
    flag = None
    if overall is not None and len(checked) >= MIN_ROWS_FOR_FLAG:
        if high < overall:
            flag = "below"
        elif low > overall:
            flag = "above"
    return RateRow(
        value=value,
        inseminations=len(services),
        checked=len(checked),
        pregnant=pregnant,
        rate_pct=_pct(rate),
        ci_low_pct=_pct(low) if checked else None,
        ci_high_pct=_pct(high) if checked else None,
        flag=flag,
    )


def _breakdown(key: str, services: list[_Service], overall: float | None) -> Breakdown:
    groups: dict[str, list[_Service]] = defaultdict(list)
    for s in services:
        value = _DIMENSIONS[key](s)
        if value is not None:
            groups[value].append(s)
    order = _ORDER.get(key)
    if order:
        values = [v for v in order if v in groups] + sorted(v for v in groups if v not in order)
    else:
        values = sorted(groups, key=lambda v: -len(groups[v]))
    return Breakdown(
        key=key,
        title=BREAKDOWN_TITLES[key],
        rows=[_rate_row(v, groups[v], overall) for v in values],
    )


def _cycles(data: _ReproData, date_to: dt.date):
    """Для каждого отёла: первое осеменение после него и осеменение, давшее стельность."""
    by_animal: dict[int, list[_Service]] = defaultdict(list)
    for s in data.services:
        by_animal[s.animal_id].append(s)
    for animal_id, calving_dates in data.calvings.items():
        services = by_animal.get(animal_id, [])
        for calving in calving_dates:
            if calving > date_to:
                continue
            in_cycle = [s for s in services if s.cycle_start == calving]
            first = in_cycle[0] if in_cycle else None
            conception = next((s for s in in_cycle if s.result == UltrasoundResult.pregnant), None)
            yield calving, first, conception


def _overall(data: _ReproData, services: list[_Service], date_from, date_to) -> ReproductionOverall:
    checked = [s for s in services if s.result is not None]
    pregnant = sum(s.result == UltrasoundResult.pregnant for s in checked)

    def in_period(date: dt.date) -> bool:
        return (date_from is None or date >= date_from) and date <= date_to

    days_open, first_service = [], []
    for calving, first, conception in _cycles(data, date_to):
        if first and in_period(first.date):
            first_service.append((first.date - calving).days)
        if conception and in_period(conception.date):
            days_open.append((conception.date - calving).days)

    returns: Counter = Counter()
    ordered = sorted(services, key=lambda s: (s.animal_id, s.date))
    for prev, cur in zip(ordered, ordered[1:]):
        if prev.animal_id != cur.animal_id or prev.cycle_start != cur.cycle_start:
            continue
        gap = (cur.date - prev.date).days
        label = next(name for name, lo, hi in RETURN_INTERVALS if lo <= gap <= hi)
        returns[label] += 1
    total_returns = sum(returns.values())

    heifers = [s for s in checked if s.parity == 0]
    cows = [s for s in checked if s.parity]
    rate = lambda items: _pct(  # noqa: E731
        sum(s.result == UltrasoundResult.pregnant for s in items) / len(items)
    ) if items else None

    return ReproductionOverall(
        inseminations=len(services),
        checked=len(checked),
        pregnant=pregnant,
        rate_pct=_share(pregnant, len(checked)),
        heifers_rate_pct=rate(heifers),
        cows_rate_pct=rate(cows),
        inseminations_per_pregnancy=round(len(checked) / pregnant, 2) if pregnant else None,
        conceptions=len(days_open),
        days_open_median=round(median(days_open)) if days_open else None,
        days_open_avg=round(mean(days_open), 1) if days_open else None,
        days_open_over_150_pct=_share(sum(d > LONG_DAYS_OPEN for d in days_open), len(days_open)),
        first_service_dim_median=round(median(first_service)) if first_service else None,
        return_intervals={name: returns[name] for name, _, _ in RETURN_INTERVALS},
        missed_heat_pct=_share(returns[RETURN_MISSED], total_returns),
    )


def _repro_insights(overall: ReproductionOverall, breakdowns: dict[str, Breakdown]) -> list[Insight]:
    insights: list[Insight] = []
    rows = {key: {r.value: r for r in b.rows} for key, b in breakdowns.items()}

    if overall.heifers_rate_pct is not None and overall.cows_rate_pct is not None:
        gap = overall.heifers_rate_pct - overall.cows_rate_pct
        if gap >= 10:
            insights.append(Insight(
                code="cows_vs_heifers",
                severity="warning",
                text=(
                    f"Тёлки становятся стельными в {overall.heifers_rate_pct:.0f}% осеменений, "
                    f"коровы — только в {overall.cows_rate_pct:.0f}%. Осеменяют те же техники, "
                    "значит основные потери — в послеотельный период у коров."
                ),
            ))

    diseases = rows.get("recent_disease", {})
    healthy = diseases.get(NO_DISEASE)
    sick = [r for v, r in diseases.items() if v != NO_DISEASE and r.checked]
    if healthy and healthy.rate_pct is not None and sick:
        sick_checked = sum(r.checked for r in sick)
        sick_rate = 100 * sum(r.pregnant for r in sick) / sick_checked
        if healthy.rate_pct - sick_rate >= 5:
            worst = min((r for r in sick if r.checked >= MIN_ROWS_FOR_FLAG), key=lambda r: r.rate_pct, default=None)
            tail = f" Хуже всего — группа «{worst.value}»: {worst.rate_pct:.0f}%." if worst else ""
            insights.append(Insight(
                code="disease_before_insemination",
                severity="warning",
                text=(
                    f"Если за {DISEASE_WINDOW_DAYS} дней до осеменения корова болела, стельность "
                    f"{sick_rate:.0f}% против {healthy.rate_pct:.0f}% у здоровых "
                    f"({sick_checked} осеменений).{tail} Таких коров стоит осеменять после "
                    "осмотра ветврача, а не по первой охоте."
                ),
            ))

    if overall.missed_heat_pct is not None and overall.missed_heat_pct >= 15:
        insights.append(Insight(
            code="missed_heats",
            severity="warning",
            text=(
                f"{overall.missed_heat_pct:.0f}% повторных осеменений сделаны через 36–48 дней: "
                "одну охоту между ними пропустили. Каждая пропущенная охота — около 21 лишнего "
                "дня без стельности. Помогут шагомеры или ежедневный обход с отметкой охоты."
            ),
        ))

    if overall.days_open_over_150_pct is not None and overall.days_open_over_150_pct >= 10:
        insights.append(Insight(
            code="long_days_open",
            severity="warning",
            text=(
                f"Сервис-период (от отёла до стельности): медиана {_days(overall.days_open_median)}, "
                f"но у {overall.days_open_over_150_pct:.0f}% коров — больше {LONG_DAYS_OPEN} дней "
                "при цели 85–115."
            ),
        ))

    for key, label in (("bull", "Бык"), ("technician", "Техник"), ("detection_method", "Способ выявления охоты")):
        for row in breakdowns[key].rows:
            if row.flag == "below":
                insights.append(Insight(
                    code=f"low_{key}",
                    severity="warning",
                    text=(
                        f"{label} {row.value}: стельность {row.rate_pct:.0f}% при средней "
                        f"{overall.rate_pct:.0f}% ({row.checked} осеменений)."
                    ),
                ))

    technicians = [r for r in breakdowns["technician"].rows if r.checked >= MIN_ROWS_FOR_FLAG]
    if len(technicians) > 1 and not any(r.flag for r in technicians):
        low = min(r.rate_pct for r in technicians)
        high = max(r.rate_pct for r in technicians)
        insights.append(Insight(
            code="technicians_equal",
            severity="info",
            text=(
                f"Техники осеменения работают одинаково ({low:.0f}–{high:.0f}%): "
                "дело не в людях, а в состоянии коров."
            ),
        ))
    return insights


def reproduction(
    db: Session, as_of: dt.date, date_from: dt.date | None = None, date_to: dt.date | None = None
) -> ReproductionReport:
    date_to = min(date_to or as_of, as_of)
    data = _load_repro(db, date_to)
    services = [s for s in data.services if date_from is None or s.date >= date_from]
    overall = _overall(data, services, date_from, date_to)
    overall_rate = overall.rate_pct / 100 if overall.rate_pct is not None else None
    breakdowns = {key: _breakdown(key, services, overall_rate) for key in BREAKDOWN_TITLES}
    return ReproductionReport(
        as_of=as_of,
        date_from=date_from,
        date_to=date_to,
        overall=overall,
        breakdowns=list(breakdowns.values()),
        insights=_repro_insights(overall, breakdowns),
    )


# ---------- Коровы с повторными неудачными осеменениями ----------


def _failed_in_row(inseminations: list[Insemination]) -> int:
    streak = 0
    for ins in inseminations:
        if ins.ultrasound_result == UltrasoundResult.open:
            streak += 1
        elif ins.ultrasound_result == UltrasoundResult.pregnant:
            streak = 0
    return streak


def repeat_breeders(db: Session, as_of: dt.date, min_failures: int = 3) -> RepeatBreedersReport:
    bulls = {b.id: b for b in db.scalars(select(Bull))}
    items: list[RepeatBreederItem] = []
    for animal in load_animals(db, in_herd_only=True):
        if animal.sex != Sex.female:
            continue
        calving_dates = sorted({c.date for c in animal.calvings if c.date <= as_of})
        last_calving = calving_dates[-1] if calving_dates else None
        cycle = sorted(
            (i for i in animal.inseminations if i.date <= as_of and (last_calving is None or i.date > last_calving)),
            key=lambda i: i.date,
        )
        if not cycle:
            continue
        last = cycle[-1]
        if last.ultrasound_result == UltrasoundResult.pregnant:
            continue
        failed = _failed_in_row(cycle)
        if failed < min_failures:
            continue

        diagnoses = sorted({
            t.diagnosis for t in animal.treatments
            if (last_calving is None or t.date >= last_calving) and t.date <= as_of
        })
        uterine = [d for d in diagnoses if disease_group(d) == UTERINE]
        days_open = (as_of - last_calving).days if last_calving else None
        cull = failed >= REPEAT_CULL_FAILURES or (days_open or 0) > REPEAT_CULL_DAYS_OPEN
        if cull:
            reasons = [plural(failed, "неудачное осеменение", "неудачных осеменения", "неудачных осеменений") + " подряд"]
            if days_open:
                reasons.append(f"{_days(days_open)} после отёла без стельности")
            recommendation = "Рассмотреть выбраковку: " + ", ".join(reasons)
        elif uterine:
            recommendation = f"Гинекологический осмотр: после отёла было «{uterine[0]}»"
        else:
            recommendation = "Осмотр ветврача перед следующим осеменением"

        used = []
        for ins in cycle:
            label = _bull_label(bulls.get(ins.bull_id), ins.bull_raw)
            if label not in used:
                used.append(label)

        items.append(RepeatBreederItem(
            animal=AnimalShort.model_validate(animal),
            group_name=animal.group.name if animal.group else None,
            failed_in_row=failed,
            inseminations_in_cycle=len(cycle),
            last_calving_date=last_calving,
            days_since_calving=days_open,
            last_insemination_date=last.date,
            last_result=last.ultrasound_result,
            bulls=used,
            diagnoses_since_calving=diagnoses,
            recommendation=recommendation,
            cull_candidate=cull,
        ))
    items.sort(key=lambda it: (-it.failed_in_row, -(it.days_since_calving or 0)))
    return RepeatBreedersReport(
        as_of=as_of,
        min_failures=min_failures,
        total=len(items),
        cull_candidates=sum(it.cull_candidate for it in items),
        items=items,
    )


# ---------- Ранний риск мастита ----------


def mastitis_evidence(db: Session, as_of: dt.date) -> MastitisEvidence:
    """Насколько соматика предсказывает мастит — по истории самой фермы."""
    cases: dict[int, list[dt.date]] = defaultdict(list)
    for animal_id, date, diagnosis in db.execute(
        select(Treatment.animal_id, Treatment.date, Treatment.diagnosis).where(Treatment.date <= as_of)
    ):
        if is_mastitis(diagnosis):
            cases[animal_id].append(date)

    tests: dict[int, list[tuple[dt.date, float, float | None]]] = defaultdict(list)
    for animal_id, date, scc, milk in db.execute(
        select(MilkTest.animal_id, MilkTest.date, MilkTest.scc_thousand, MilkTest.milk_kg)
        .where(MilkTest.scc_thousand.is_not(None), MilkTest.date <= as_of)
        .order_by(MilkTest.animal_id, MilkTest.date)
    ):
        tests[animal_id].append((date, scc, milk))

    buckets: dict[str, list[int]] = {"normal": [0, 0], "subclinical": [0, 0], "high": [0, 0]}
    milk_by: dict[str, list[float]] = {"normal": [], "high": []}
    for animal_id, rows in tests.items():
        animal_cases = cases.get(animal_id, [])
        for date, scc, milk in rows:
            bucket = "high" if scc > SCC_HIGH else "subclinical" if scc > SCC_SUBCLINICAL else "normal"
            hit = any(0 < (c - date).days <= MASTITIS_HORIZON_DAYS for c in animal_cases)
            buckets[bucket][0] += hit
            buckets[bucket][1] += 1
            if milk is not None and bucket in milk_by:
                milk_by[bucket].append(milk)

    warned = with_test = 0
    for animal_id, animal_cases in cases.items():
        for case in animal_cases:
            prior = [scc for date, scc, _ in tests.get(animal_id, []) if 0 < (case - date).days <= MASTITIS_HORIZON_DAYS]
            if prior:
                with_test += 1
                warned += prior[-1] > SCC_SUBCLINICAL

    def rate(bucket: str) -> float | None:
        hits, total = buckets[bucket]
        return _share(hits, total)

    normal = rate("normal")
    subclinical = buckets["subclinical"][0] + buckets["high"][0]
    subclinical_total = buckets["subclinical"][1] + buckets["high"][1]
    above_200 = _share(subclinical, subclinical_total)
    high = rate("high")
    loss = (
        round(mean(milk_by["normal"]) - mean(milk_by["high"]), 1)
        if milk_by["normal"] and milk_by["high"] else None
    )
    return MastitisEvidence(
        horizon_days=MASTITIS_HORIZON_DAYS,
        tests=sum(b[1] for b in buckets.values()),
        mastitis_cases=sum(len(c) for c in cases.values()),
        rate_normal_pct=normal,
        rate_above_200_pct=above_200,
        rate_above_400_pct=high,
        risk_ratio_above_400=round(high / normal, 1) if high and normal else None,
        cases_with_prior_test=with_test,
        cases_warned_pct=_share(warned, with_test),
        milk_loss_kg_above_400=loss,
    )


def _mastitis_insights(evidence: MastitisEvidence) -> list[Insight]:
    insights = []
    if evidence.risk_ratio_above_400 and evidence.risk_ratio_above_400 >= 2:
        insights.append(Insight(
            code="scc_predicts_mastitis",
            severity="warning",
            text=(
                f"После дойки с соматикой выше {SCC_HIGH} тыс. мастит в ближайшие "
                f"{evidence.horizon_days} дней лечили у {evidence.rate_above_400_pct:.0f}% коров, "
                f"при норме — у {evidence.rate_normal_pct:.0f}%: риск в "
                f"{plural(round(evidence.risk_ratio_above_400), 'раз', 'раза', 'раз')} выше."
            ),
        ))
    if evidence.cases_warned_pct is not None and evidence.cases_warned_pct >= 25:
        insights.append(Insight(
            code="mastitis_could_be_caught",
            severity="warning",
            text=(
                f"В {evidence.cases_warned_pct:.0f}% случаев мастита предыдущая контрольная дойка "
                f"уже показывала соматику выше {SCC_SUBCLINICAL} тыс. Эти коровы попадают "
                "в список «риск мастита» до клиники — их можно проверить и лечить раньше."
            ),
        ))
    if evidence.milk_loss_kg_above_400 and evidence.milk_loss_kg_above_400 > 0.5:
        insights.append(Insight(
            code="scc_milk_loss",
            severity="info",
            text=(
                f"Коровы с соматикой выше {SCC_HIGH} тыс. дают в среднем на "
                f"{evidence.milk_loss_kg_above_400} кг молока в день меньше."
            ),
        ))
    return insights


def mastitis_risk(db: Session, as_of: dt.date) -> MastitisRiskReport:
    items: list[MastitisRiskItem] = []
    for animal in load_animals(db, in_herd_only=True):
        if animal.sex != Sex.female:
            continue
        tests = [t for t in animal.milk_tests if t.date <= as_of and t.scc_thousand is not None]
        if not tests:
            continue
        last = tests[-1]
        if (as_of - last.date).days > RECENT_TEST_DAYS or last.scc_thousand <= SCC_SUBCLINICAL:
            continue
        calvings = [c.date for c in animal.calvings if c.date <= as_of]
        if calvings and max(calvings) > last.date:
            continue  # после дойки был отёл — новая лактация, старая соматика не показательна

        mastitis = sorted(t.date for t in animal.treatments if is_mastitis(t.diagnosis) and t.date <= as_of)
        if mastitis and (as_of - mastitis[-1]).days <= UNDER_TREATMENT_DAYS:
            continue  # уже лечится

        prev = tests[-2] if len(tests) > 1 else None
        two_in_row = prev is not None and prev.scc_thousand > SCC_SUBCLINICAL
        if last.scc_thousand > SCC_HIGH:
            level, reason = "high", f"соматика {last.scc_thousand:.0f} тыс. (выше {SCC_HIGH})"
        elif two_in_row:
            level, reason = "high", f"соматика выше {SCC_SUBCLINICAL} тыс. две дойки подряд"
        else:
            level, reason = "medium", f"соматика {last.scc_thousand:.0f} тыс. (выше {SCC_SUBCLINICAL})"
        if prev and prev.milk_kg and last.milk_kg and last.milk_kg < prev.milk_kg * 0.85:
            reason += f", удой упал с {prev.milk_kg:g} до {last.milk_kg:g} кг"
        if mastitis:
            reason += "; мастит уже был " + plural(len(mastitis), "раз", "раза", "раз")

        items.append(MastitisRiskItem(
            animal=AnimalShort.model_validate(animal),
            group_name=animal.group.name if animal.group else None,
            level=level,
            test_date=last.date,
            scc_thousand=last.scc_thousand,
            prev_scc_thousand=prev.scc_thousand if prev else None,
            milk_kg=last.milk_kg,
            prev_milk_kg=prev.milk_kg if prev else None,
            mastitis_cases=len(mastitis),
            last_mastitis_date=mastitis[-1] if mastitis else None,
            reason=reason,
            recommendation=(
                "Проверить вымя и сделать экспресс-тест по четвертям (CMT); доить последней"
                if level == "high"
                else "Проверить на следующей дойке экспресс-тестом (CMT)"
            ),
        ))
    items.sort(key=lambda it: (it.level != "high", -it.scc_thousand))
    evidence = mastitis_evidence(db, as_of)
    return MastitisRiskReport(
        as_of=as_of,
        thresholds={"subclinical": SCC_SUBCLINICAL, "high": SCC_HIGH},
        high=sum(it.level == "high" for it in items),
        medium=sum(it.level == "medium" for it in items),
        evidence=evidence,
        insights=_mastitis_insights(evidence),
        items=items,
    )


# ---------- Сводка для руководителя ----------


def overview(db: Session, as_of: dt.date) -> AnalyticsOverview:
    from app.services import breeding  # breeding сам использует помощники отсюда

    repro = reproduction(db, as_of)
    breeders = repeat_breeders(db, as_of)
    mastitis = mastitis_risk(db, as_of)
    inbreeding = breeding.history(db, as_of)
    insights = list(repro.insights) + list(inbreeding.insights) + list(mastitis.insights)
    if breeders.total:
        insights.append(Insight(
            code="repeat_breeders",
            severity="warning",
            text=(
                f"В стаде {breeders.total} коров с 3 и более неудачными осеменениями подряд, "
                f"из них {breeders.cull_candidates} — кандидаты на выбраковку. "
                "Каждое лишнее осеменение — доза семени и ещё 3 недели без стельности."
            ),
        ))
    return AnalyticsOverview(
        as_of=as_of,
        reproduction=repro.overall,
        repeat_breeders=breeders.total,
        cull_candidates=breeders.cull_candidates,
        mastitis_high=mastitis.high,
        mastitis_medium=mastitis.medium,
        mastitis_evidence=mastitis.evidence,
        insights=insights,
    )
