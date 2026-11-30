"""Сборка паспорта животного из всех журналов."""

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Animal, AuditLog, Bull, Calving, Insemination, Movement
from app.schemas import (
    AnimalOut,
    AnimalShort,
    AuditOut,
    BullOut,
    CalvingOut,
    DisposalOut,
    InseminationOut,
    LactationOut,
    MovementOut,
    PassportOut,
    TimelineItem,
    TreatmentOut,
    VetEventOut,
)
from app.schemas import Issue
from app.services import breeding, herd_logic
from app.services.completeness import DataWindow, find_issues
from app.i18n import t

PASSPORT_LOAD = (
    selectinload(Animal.group),
    selectinload(Animal.mother),
    selectinload(Animal.father),
    selectinload(Animal.inseminations).selectinload(Insemination.bull),
    selectinload(Animal.calvings).selectinload(Calving.calf),
    selectinload(Animal.milk_tests),
    selectinload(Animal.treatments),
    selectinload(Animal.vet_events),
    selectinload(Animal.movements).selectinload(Movement.from_group),
    selectinload(Animal.movements).selectinload(Movement.to_group),
    selectinload(Animal.disposal),
)

HISTORY_LIMIT = 50
PEDIGREE_CODES = ("related_insemination", "inbred_animal")



def build_timeline(animal: Animal) -> list[TimelineItem]:
    items: list[TimelineItem] = []

    def add(date, kind, title, details, entity_id):
        if date is not None:
            items.append(
                TimelineItem(
                    date=date, kind=kind, title=title, details=details, entity_id=entity_id
                )
            )

    add(animal.birth_date, "birth", t("tl.birth"), animal.origin, animal.id)
    if animal.arrival_date and animal.arrival_date != animal.birth_date:
        add(animal.arrival_date, "arrival", t("tl.arrival"), animal.origin, animal.id)

    for ins in animal.inseminations:
        bull = ins.bull.code if ins.bull else ins.bull_raw
        details = ", ".join(x for x in (t("tl.bull", bull=bull) if bull else None, ins.technician) if x)
        add(ins.date, "insemination", t("tl.insemination"), details or None, ins.id)
        if ins.ultrasound_date or ins.ultrasound_result:
            result = t(f"us.{ins.ultrasound_result.value}") if ins.ultrasound_result else t("us.missing")
            add(ins.ultrasound_date or ins.date, "ultrasound", t("tl.ultrasound"), result, ins.id)
    for c in animal.calvings:
        calf = t("tl.calf", inv=c.calf.inv_number) if c.calf else None
        details = ", ".join(
            x for x in (t("tl.lactation", n=c.lactation_number) if c.lactation_number else None, c.ease, calf) if x
        )
        add(c.date, "calving", t("tl.calving"), details or None, c.id)
    for tr in animal.treatments:
        add(tr.date, "treatment", tr.diagnosis, tr.drug, tr.id)
    for v in animal.vet_events:
        add(v.date, "vet_event", v.event, v.product, v.id)
    for m in animal.movements:
        add(m.date, "movement", t("tl.movement", group=m.to_group.name), m.reason, m.id)
    if animal.disposal:
        d = animal.disposal
        add(d.date, "disposal", t(f"disposal.{d.kind.value}"), d.reason, d.id)

    items.sort(key=lambda item: item.date, reverse=True)
    return items


def pedigree_context(db: Session, whole_herd: bool = False):
    """Родословная и клички быков: для одного паспорта — запросами по месту, для стада — одним словарём."""
    lookup = breeding._dict_lookup(db)[0] if whole_herd else breeding._orm_lookup(db)
    bull_names = {bid: name for bid, name in db.execute(select(Bull.id, Bull.name))}
    return lookup, bull_names


def pedigree_issues(animal: Animal, lookup, bull_names: dict[int, str]) -> list[Issue]:
    """Родство в истории самого животного — главная находка в данных фермы.

    1. Корову осеменяли быком из её же родословной (отец, дед по матери…).
    2. Само животное родилось от такого спаривания.
    Порог тот же, что при подборе быка: инбридинг телёнка от 6,25% — «нельзя».
    """
    issues: list[Issue] = []

    line = breeding.sire_line(animal.id, lookup)
    related = []
    for ins in sorted(animal.inseminations, key=lambda i: i.date):
        if ins.bull_id is None:
            continue
        f, generation = breeding.inbreeding(line, ins.bull_id)
        if f >= breeding.FORBIDDEN_F:
            bull = bull_names.get(ins.bull_id, str(ins.bull_id))
            related.append(t(
                "issue.detail.related_insemination", date=f"{ins.date:%d.%m.%Y}", bull=bull,
                relation=breeding._relation(generation), pct=breeding._pct(f),
            ))
    if related:
        issues.append(Issue(
            code="related_insemination", severity="warning",
            message=t("issue.related_insemination") + ": " + "; ".join(related),
        ))

    if animal.mother_id is not None and animal.father_id is not None:
        f, generation = breeding.inbreeding(breeding.sire_line(animal.mother_id, lookup), animal.father_id)
        if f > 0:
            bull = bull_names.get(animal.father_id, str(animal.father_id))
            issues.append(Issue(
                code="inbred_animal", severity="warning" if f >= breeding.FORBIDDEN_F else "info",
                message=t("issue.inbred_animal") + ": " + t(
                    "issue.detail.inbred_animal", bull=bull, relation=breeding._relation(generation), pct=breeding._pct(f),
                ),
            ))
    return issues


def load_animal(db: Session, animal_id: int) -> Animal | None:
    return db.scalars(select(Animal).options(*PASSPORT_LOAD).where(Animal.id == animal_id)).one_or_none()


def build_passport(db: Session, animal: Animal, as_of: dt.date | None = None) -> PassportOut:
    as_of = as_of or herd_logic.data_as_of(db)
    offspring = db.scalars(
        select(Animal).where(Animal.mother_id == animal.id).order_by(Animal.birth_date)
    ).all()
    history = db.scalars(
        select(AuditLog)
        .where(AuditLog.animal_id == animal.id)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(HISTORY_LIMIT)
    ).all()

    return PassportOut(
        as_of=as_of,
        animal=AnimalOut.model_validate(animal),
        mother=AnimalShort.model_validate(animal.mother) if animal.mother else None,
        father=BullOut.model_validate(animal.father) if animal.father else None,
        offspring=[AnimalShort.model_validate(a) for a in offspring],
        repro_state=herd_logic.repro_state(animal),
        expected_calving_date=herd_logic.expected_calving_date(animal),
        milk_withdrawal_until=herd_logic.active_withdrawal_until(animal, as_of),
        issues=find_issues(animal, as_of, DataWindow.load(db)) + pedigree_issues(animal, *pedigree_context(db)),
        lactations=[LactationOut.model_validate(lac) for lac in herd_logic.lactations(animal)],
        inseminations=[InseminationOut.model_validate(i) for i in animal.inseminations],
        calvings=[CalvingOut.model_validate(c) for c in animal.calvings],
        treatments=[TreatmentOut.model_validate(t) for t in animal.treatments],
        vet_events=[VetEventOut.model_validate(v) for v in animal.vet_events],
        movements=[MovementOut.model_validate(m) for m in animal.movements],
        disposal=DisposalOut.model_validate(animal.disposal) if animal.disposal else None,
        timeline=build_timeline(animal),
        history=[AuditOut.model_validate(h) for h in history],
    )


# Какие пункты ленты относятся к журналу
_TIMELINE_KINDS = {"inseminations": {"insemination", "ultrasound"}, "vet_events": {"vet_event"}}


def hide_for_role(passport: PassportOut, hidden: set[str]) -> PassportOut:
    """Убрать из паспорта журналы, которые роль не видит. Замечания остаются: они касаются всех."""
    if not hidden:
        return passport
    update: dict = {"hidden_sections": sorted(hidden)}
    for name in hidden:
        if name in ("inseminations", "vet_events"):
            update[name] = []
    kinds = set().union(*(_TIMELINE_KINDS.get(n, set()) for n in hidden))
    update["timeline"] = [i for i in passport.timeline if i.kind not in kinds]
    update["history"] = [h for h in passport.history if h.entity not in hidden]
    return passport.model_copy(update=update)
