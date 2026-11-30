"""Подбор быка без близкородственного спаривания.

Отцом в паспорте всегда записан бык (семя), родословная быков в учёте хозяйства не ведётся.
Поэтому общий предок у будущего телёнка возможен, только если сам бык уже есть
в родословной коровы по материнской линии: отец, отец матери, отец бабушки…

Коэффициент инбридинга телёнка по Райту: F = Σ (1/2)^(n+1), где n — через сколько
поколений бык встречается в родословной коровы (отец — 1, дед по матери — 2…).
Отец × дочь = 25%, дед × внучка = 12,5%, прадед = 6,25%.
Порог «нельзя» — 6,25% и выше (обычная зоотехническая граница), ниже — «осторожно».
"""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from statistics import mean

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Animal, AnimalStatus, Bull, Insemination, Sex, UltrasoundResult
from app.schemas import (
    AnimalShort,
    BreedingPlan,
    BreedingPlanItem,
    BullAdvice,
    BullOption,
    BullOut,
    ForbiddenBull,
    InbredAnimal,
    InbreedingReport,
    Insight,
    PedigreeBull,
    RelatedBull,
)
from app.services import herd_logic
from app.i18n import count, t
from app.services.analytics import wilson
from app.services.cache import cached

PEDIGREE_DEPTH = 5
FORBIDDEN_F = 0.0625
HEIFER_BREEDING_AGE_DAYS = 395  # ~13 месяцев
VOLUNTARY_WAITING_DAYS = 45  # после отёла раньше не осеменяют
MIN_CHECKED_FOR_RATE = 30
MIN_DAUGHTERS = 5

# Постоянные коды родства (для API) по поколению; подписи — в словаре i18n
RELATION_CODES = {1: "father", 2: "dam_sire", 3: "granddam_sire", 4: "ancestor_4", 5: "ancestor_5"}

Lookup = Callable[[int], tuple[int | None, int | None] | None]

# Мясные породы: таким семенем осеменяют для откорма, ремонтных тёлок от них не оставляют
_BEEF_BREEDS = ("ангус", "абердин", "герефорд", "белоголов", "лимузин", "шароле", "салерс", "обрак")


def is_beef_breed(breed: str | None) -> bool:
    return bool(breed) and any(k in breed.lower() for k in _BEEF_BREEDS)


# ---------- Родословная ----------


def sire_line(animal_id: int, lookup: Lookup, depth: int = PEDIGREE_DEPTH) -> list[tuple[int, int]]:
    """Быки в родословной по материнской линии: [(bull_id, поколение)].

    `lookup(id) -> (mother_id, father_id)` — так одна функция работает и с ORM,
    и со словарём всего стада.
    """
    result = []
    current = lookup(animal_id)
    generation = 1
    seen = {animal_id}
    while current is not None and generation <= depth:
        mother_id, father_id = current
        if father_id is not None:
            result.append((father_id, generation))
        if mother_id is None or mother_id in seen:  # защита от петли в ошибочных данных
            break
        seen.add(mother_id)
        current = lookup(mother_id)
        generation += 1
    return result


def inbreeding(line: list[tuple[int, int]], bull_id: int) -> tuple[float, int | None]:
    """F телёнка от этого быка и ближайшее поколение, где бык встречается у коровы."""
    generations = [g for b, g in line if b == bull_id]
    f = sum(0.5 ** (g + 1) for g in generations)
    return f, min(generations) if generations else None


def _orm_lookup(db: Session) -> Lookup:
    def lookup(animal_id: int):
        animal = db.get(Animal, animal_id)
        return (animal.mother_id, animal.father_id) if animal else None

    return lookup


def _dict_lookup(db: Session) -> tuple[Lookup, dict[int, tuple[int | None, int | None]]]:
    parents = {aid: (m, f) for aid, m, f in db.execute(select(Animal.id, Animal.mother_id, Animal.father_id))}
    return parents.get, parents


def _risk(f: float) -> str:
    if f >= FORBIDDEN_F:
        return "forbidden"
    return "caution" if f > 0 else "ok"


def _pct(value: float) -> float:
    return round(value * 100, 2)


def _relation(generation: int | None) -> str | None:
    return t(f"relation.{_relation_code(generation)}", n=generation) if generation else None


def _relation_code(generation: int) -> str:
    return RELATION_CODES.get(generation, "ancestor_n")


def related_bull(db: Session, animal: Animal, bull_id: int) -> RelatedBull | None:
    """Проверка одного осеменения (для журнала): None — родства нет."""
    line = sire_line(animal.id, _orm_lookup(db))
    f, generation = inbreeding(line, bull_id)
    if not f:
        return None
    return RelatedBull(relation=_relation(generation), inbreeding_pct=_pct(f), risk=_risk(f))


# ---------- Показатели быков ----------


@dataclass
class _BullStats:
    checked: int = 0
    pregnant: int = 0
    daughters_milk: list[float] = field(default_factory=list)


def _bull_stats(db: Session) -> tuple[dict[int, _BullStats], float | None, float | None]:
    stats: dict[int, _BullStats] = defaultdict(_BullStats)
    rows = db.execute(
        select(Insemination.bull_id, Insemination.ultrasound_result, func.count())
        .where(Insemination.bull_id.is_not(None), Insemination.ultrasound_result.is_not(None))
        .group_by(Insemination.bull_id, Insemination.ultrasound_result)
    )
    for bull_id, result, count in rows:
        stats[bull_id].checked += count
        if result == UltrasoundResult.pregnant:
            stats[bull_id].pregnant += count
    checked = sum(s.checked for s in stats.values())
    overall_rate = sum(s.pregnant for s in stats.values()) / checked if checked else None

    # Средний суточный удой дочерей в первую лактацию — простая оценка быка по потомству
    first_lactation: list[float] = []
    females = db.scalars(
        select(Animal)
        .where(Animal.sex == Sex.female)
        .options(selectinload(Animal.calvings), selectinload(Animal.milk_tests))
    )
    for daughter in females:
        if not daughter.calvings:
            continue
        lactation = next((lac for lac in herd_logic.lactations(daughter) if lac["start_date"]), None)
        if lactation is None or lactation["avg_milk_kg"] is None or lactation["tests_count"] < 3:
            continue
        first_lactation.append(lactation["avg_milk_kg"])
        if daughter.father_id is not None:
            stats[daughter.father_id].daughters_milk.append(lactation["avg_milk_kg"])
    herd_milk = mean(first_lactation) if first_lactation else None
    return stats, overall_rate, herd_milk


def _options(
    bulls: list[Bull],
    line: list[tuple[int, int]],
    stats: dict[int, _BullStats],
    overall_rate: float | None,
    herd_milk: float | None,
) -> list[BullOption]:
    options = []
    for bull in bulls:
        f, generation = inbreeding(line, bull.id)
        risk = _risk(f)
        s = stats.get(bull.id, _BullStats())
        rate = s.pregnant / s.checked if s.checked else None
        flag = None
        if overall_rate is not None and s.checked >= MIN_CHECKED_FOR_RATE:
            low, high = wilson(s.pregnant, s.checked)
            flag = "below" if high < overall_rate else "above" if low > overall_rate else None
        daughters = s.daughters_milk
        daughters_avg = round(mean(daughters), 1) if len(daughters) >= MIN_DAUGHTERS else None
        diff = round(daughters_avg - herd_milk, 1) if daughters_avg is not None and herd_milk is not None else None
        beef = is_beef_breed(bull.breed)

        reasons = []
        if risk == "forbidden":
            reasons.append(t("bull.reason.forbidden", relation=_relation(generation), pct=f"{_pct(f):g}"))
        elif risk == "caution":
            reasons.append(t("bull.reason.caution", relation=_relation(generation), pct=f"{_pct(f):g}"))
        if beef:
            reasons.append(t("bull.reason.beef", breed=bull.breed))
        if rate is not None:
            mark = t(f"bull.reason.rate_{flag}") if flag else ""
            reasons.append(t("bull.reason.rate", rate=f"{rate * 100:.0f}", checked=s.checked, mark=mark))
        if diff is not None:
            sign = "+" if diff >= 0 else "−"
            reasons.append(
                t(
                    "bull.reason.daughters",
                    milk=f"{daughters_avg:g}",
                    diff=f"{sign}{abs(diff):g}",
                    daughters=count(len(daughters), "daughter"),
                )
            )

        options.append(BullOption(
            bull=BullOut.model_validate(bull),
            risk=risk,
            allowed=risk != "forbidden",
            relation=_relation(generation),
            inbreeding_pct=_pct(f),
            beef_bull=beef,
            conception_rate_pct=round(rate * 100, 1) if rate is not None else None,
            inseminations_checked=s.checked,
            conception_flag=flag,
            daughters_with_milk=len(daughters),
            daughters_avg_milk_kg=daughters_avg,
            daughters_milk_diff_kg=diff,
            reasons=reasons,
        ))

    flag_rank = {"above": 0, None: 1, "below": 2}
    risk_rank = {"ok": 0, "caution": 1, "forbidden": 2}
    options.sort(key=lambda o: (
        risk_rank[o.risk],
        o.beef_bull,
        flag_rank[o.conception_flag],
        -(o.daughters_milk_diff_kg if o.daughters_milk_diff_kg is not None else -99),
        -(o.conception_rate_pct or 0),
    ))
    return options


def _pedigree_bulls(line: list[tuple[int, int]], bulls: dict[int, Bull]) -> list[PedigreeBull]:
    return [
        PedigreeBull(bull=BullOut.model_validate(bulls[b]), generation=g, relation=_relation(g))
        for b, g in line
        if b in bulls
    ]


def _suitable(options: list[BullOption]) -> list[BullOption]:
    """Кого можно рекомендовать: без родства и молочной породы; если таких нет — любые разрешённые."""
    best = [o for o in options if o.risk == "ok" and not o.beef_bull]
    return best or [o for o in options if o.allowed]


def advice(db: Session, animal: Animal) -> BullAdvice:
    bulls = list(db.scalars(select(Bull).order_by(Bull.code)))
    stats, overall_rate, herd_milk = _bull_stats(db)
    line = sire_line(animal.id, _orm_lookup(db))
    options = _options(bulls, line, stats, overall_rate, herd_milk)
    suitable = _suitable(options)
    recommended = suitable[0] if suitable else None
    forbidden = [o for o in options if o.risk == "forbidden"]
    if animal.sex != Sex.female:
        message = t("bull.msg.female_only")
    elif forbidden:
        names = ", ".join(f"{o.bull.name or o.bull.code} ({o.relation})" for o in forbidden)
        message = t("bull.msg.forbidden", names=names)
        if recommended:
            message += " " + t("bull.msg.recommend", bull=recommended.bull.name or recommended.bull.code)
    else:
        message = t("bull.msg.no_relatives")
        if recommended:
            message += " " + t("bull.msg.recommend", bull=recommended.bull.name or recommended.bull.code)
    return BullAdvice(
        animal=AnimalShort.model_validate(animal),
        breed=animal.breed,
        pedigree_bulls=_pedigree_bulls(line, {b.id: b for b in bulls}),
        herd_first_lactation_milk_kg=round(herd_milk, 1) if herd_milk is not None else None,
        recommended=recommended,
        options=options,
        message=message,
    )


# ---------- План осеменения по стаду ----------


def _needs_breeding(animal: Animal, as_of: dt.date) -> str | None:
    """Категория, если животное пора осеменять, иначе None."""
    if animal.sex != Sex.female or animal.status != AnimalStatus.in_herd:
        return None
    if herd_logic.repro_state(animal) not in ("open", "not_inseminated"):
        return None
    calvings = [c.date for c in animal.calvings if c.date <= as_of]
    if calvings:
        return "cow" if (as_of - max(calvings)).days >= VOLUNTARY_WAITING_DAYS else None
    if animal.birth_date and (as_of - animal.birth_date).days >= HEIFER_BREEDING_AGE_DAYS:
        return "heifer"
    return None


@cached
def plan(db: Session, as_of: dt.date) -> BreedingPlan:
    bulls = list(db.scalars(select(Bull).order_by(Bull.code)))
    stats, overall_rate, herd_milk = _bull_stats(db)
    lookup, _ = _dict_lookup(db)
    animals = db.scalars(
        select(Animal)
        .where(Animal.status == AnimalStatus.in_herd, Animal.sex == Sex.female)
        .options(
            selectinload(Animal.group),
            selectinload(Animal.calvings),
            selectinload(Animal.inseminations),
        )
        .order_by(Animal.inv_number)
    )
    items = []
    for animal in animals:
        category = _needs_breeding(animal, as_of)
        if category is None:
            continue
        line = sire_line(animal.id, lookup)
        options = _options(bulls, line, stats, overall_rate, herd_milk)
        suitable = _suitable(options)
        recommended = suitable[0] if suitable else None
        items.append(BreedingPlanItem(
            animal=AnimalShort.model_validate(animal),
            group_name=animal.group.name if animal.group else None,
            category=category,
            category_label=t(f"plan.category.{category}"),
            repro_state=herd_logic.repro_state(animal),
            recommended=recommended.bull if recommended else None,
            recommended_reasons=recommended.reasons if recommended else [],
            alternatives=[o.bull for o in suitable[1:3]],
            forbidden=[
                ForbiddenBull(bull=o.bull, relation=o.relation or "", inbreeding_pct=o.inbreeding_pct)
                for o in options
                if o.risk == "forbidden"
            ],
        ))
    return BreedingPlan(
        as_of=as_of,
        total=len(items),
        with_forbidden_bulls=sum(bool(i.forbidden) for i in items),
        load_by_bull=dict(Counter(i.recommended.code for i in items if i.recommended).most_common()),
        items=items,
    )


# ---------- Что уже произошло: родственные осеменения в истории ----------


def history(db: Session, as_of: dt.date) -> InbreedingReport:
    lookup, parents = _dict_lookup(db)
    lines: dict[int, list[tuple[int, int]]] = {}

    def line_of(animal_id: int):
        if animal_id not in lines:
            lines[animal_id] = sire_line(animal_id, lookup)
        return lines[animal_id]

    by_relation: Counter = Counter()
    pregnant_by_relation: Counter = Counter()
    total = 0
    for animal_id, bull_id, result in db.execute(
        select(Insemination.animal_id, Insemination.bull_id, Insemination.ultrasound_result)
        .where(Insemination.bull_id.is_not(None), Insemination.date <= as_of)
    ):
        total += 1
        f, generation = inbreeding(line_of(animal_id), bull_id)
        if f >= FORBIDDEN_F:
            relation = _relation_code(generation)
            by_relation[relation] += 1
            if result == UltrasoundResult.pregnant:
                pregnant_by_relation[relation] += 1

    # Уже родившиеся инбредные животные: отец есть в родословной матери
    inbred: list[InbredAnimal] = []
    bulls = {b.id: b for b in db.scalars(select(Bull))}
    candidates = [
        (aid, mother_id, father_id)
        for aid, (mother_id, father_id) in parents.items()
        if mother_id is not None and father_id is not None
    ]
    inbred_ids = {}
    for aid, mother_id, father_id in candidates:
        # Бык — предок матери в поколении g: F телёнка = (1/2)^(g+1), ровно как при подборе
        f, generation = inbreeding(line_of(mother_id), father_id)
        if f > 0:
            inbred_ids[aid] = (f, generation, father_id)
    for chunk_start in range(0, len(inbred_ids), 500):
        chunk = list(inbred_ids)[chunk_start : chunk_start + 500]
        for animal in db.scalars(select(Animal).where(Animal.id.in_(chunk))):
            f, generation, father_id = inbred_ids[animal.id]
            bull = bulls.get(father_id)
            inbred.append(InbredAnimal(
                animal=AnimalShort.model_validate(animal),
                birth_date=animal.birth_date,
                father=BullOut.model_validate(bull) if bull else None,
                inbreeding_pct=_pct(f),
                note=t("inbred.note", relation=_relation(generation)),
            ))
    inbred.sort(key=lambda i: (-i.inbreeding_pct, i.animal.inv_number))

    related = sum(by_relation.values())
    insights = []
    if related:
        father = by_relation.get("father", 0)
        text = t("inbred.insight.related", related=count(related, "insemination"), total=total)
        if father:
            text += t("inbred.insight.father", father=father)
        in_herd = sum(1 for i in inbred if i.animal.status == AnimalStatus.in_herd)
        text += t("inbred.insight.born", born=count(len(inbred), "inbred_animal"), in_herd=in_herd)
        insights.append(Insight(code="inbreeding", severity="warning", text=text))

    return InbreedingReport(
        as_of=as_of,
        inseminations=total,
        related_inseminations=related,
        related_by_relation=dict(by_relation),
        related_pregnant_by_relation=dict(pregnant_by_relation),
        relation_labels={code: t(f"relation.{code}", n="") for code in by_relation},
        inbred_animals=len(inbred),
        inbred_in_herd=sum(1 for i in inbred if i.animal.status == AnimalStatus.in_herd),
        items=inbred,
        insights=insights,
    )
