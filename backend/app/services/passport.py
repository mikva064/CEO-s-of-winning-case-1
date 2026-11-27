"""Сборка паспорта животного из всех журналов."""

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Animal, AuditLog, Calving, Insemination, Movement, UltrasoundResult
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
from app.services import herd_logic
from app.services.completeness import DataWindow, find_issues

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

_DISPOSAL_TITLES = {"sale": "Продажа", "cull": "Выбраковка", "death": "Падёж"}
_ULTRASOUND_TITLES = {UltrasoundResult.pregnant: "стельная", UltrasoundResult.open: "яловая"}


def build_timeline(animal: Animal) -> list[TimelineItem]:
    items: list[TimelineItem] = []

    def add(date, kind, title, details, entity_id):
        if date is not None:
            items.append(
                TimelineItem(
                    date=date, kind=kind, title=title, details=details, entity_id=entity_id
                )
            )

    add(animal.birth_date, "birth", "Рождение", animal.origin, animal.id)
    if animal.arrival_date and animal.arrival_date != animal.birth_date:
        add(animal.arrival_date, "arrival", "Поступление на комплекс", animal.origin, animal.id)

    for ins in animal.inseminations:
        bull = ins.bull.code if ins.bull else ins.bull_raw
        add(ins.date, "insemination", "Осеменение", f"бык {bull or '—'}, {ins.technician or ''}".strip(", "), ins.id)
        if ins.ultrasound_date or ins.ultrasound_result:
            result = _ULTRASOUND_TITLES.get(ins.ultrasound_result, "результат не внесён")
            add(ins.ultrasound_date or ins.date, "ultrasound", "УЗИ на стельность", result, ins.id)
    for c in animal.calvings:
        calf = f"телёнок инв. № {c.calf.inv_number}" if c.calf else None
        details = ", ".join(
            x for x in (f"лактация {c.lactation_number}" if c.lactation_number else None, c.ease, calf) if x
        )
        add(c.date, "calving", "Отёл", details or None, c.id)
    for t in animal.treatments:
        add(t.date, "treatment", t.diagnosis, t.drug, t.id)
    for v in animal.vet_events:
        add(v.date, "vet_event", v.event, v.product, v.id)
    for m in animal.movements:
        add(m.date, "movement", f"Перевод в «{m.to_group.name}»", m.reason, m.id)
    if animal.disposal:
        d = animal.disposal
        add(d.date, "disposal", _DISPOSAL_TITLES[d.kind.value], d.reason, d.id)

    items.sort(key=lambda item: item.date, reverse=True)
    return items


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
        issues=find_issues(animal, as_of, DataWindow.load(db)),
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
