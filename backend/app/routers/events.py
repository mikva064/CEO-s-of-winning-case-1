"""Журналы событий: осеменения, отёлы, контрольные дойки, лечение, ветмероприятия,
перемещения, выбытие.

Все журналы устроены одинаково (список, карточка, создание, правка, удаление),
поэтому роутеры собираются из одного описания `EventSpec`. Особенности
конкретного журнала — в хуках `build`, `validate`, `after_create`, `after_delete`.
"""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, schemas
from app.config import settings
from app.models import (
    DISPOSAL_STATUS,
    Animal,
    AnimalStatus,
    Bull,
    Calving,
    Disposal,
    HerdGroup,
    Insemination,
    MilkTest,
    Movement,
    Role,
    Sex,
    Treatment,
    User,
    VetEvent,
)
from app.permissions import WRITE_ROLES, hidden_journals
from app.security import CurrentUser, DbSession, require_roles
from app.services import breeding
from app.i18n import t

Hook = Callable[[Session, Any, User], None]


@dataclass
class EventSpec:
    model: type
    path: str
    tag: str
    create_schema: type[BaseModel]
    out_schema: type[BaseModel]
    patch_schema: type[BaseModel] | None = None
    female_only: bool = False
    allowed_after_disposal: bool = False
    # Создать объект из запроса (по умолчанию — все поля запроса как есть)
    build: Callable[[Session, BaseModel, Animal, User], Any] | None = None
    # Доп. проверки для создания и правки
    validate: Callable[[Session, Any, Animal], None] | None = None
    after_create: Hook | None = None
    after_delete: Hook | None = None
    write_roles: set[Role] = field(default_factory=set)


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=message)


def _get_or_404(db: Session, model: type, item_id: int, label: str):
    obj = db.get(model, item_id)
    if obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=t(f"err.not_found.{label}"))
    return obj


def _check_common(spec: EventSpec, obj: Any, animal: Animal) -> None:
    """Общие правила для всех журналов: дата не в будущем, не раньше рождения, не после выбытия."""
    if obj.date > dt.date.today():
        raise _unprocessable(t("err.date_in_future"))
    if settings.as_of_date is not None and obj.date > settings.as_of_date:
        # Дата отчётов закреплена (демо на исторической выгрузке): запись позже неё не попала бы
        # ни в задачи, ни в «молоко не сдавать» — лучше сразу сказать об этом
        raise _unprocessable(t("err.date_after_as_of", date=f"{settings.as_of_date:%d.%m.%Y}"))
    if animal.birth_date and obj.date < animal.birth_date:
        raise _unprocessable(t("err.date_before_birth"))
    if spec.female_only and animal.sex != Sex.female:
        raise _unprocessable(t("err.female_only"))
    if (
        not spec.allowed_after_disposal
        and animal.disposal is not None
        and obj.date > animal.disposal.date
    ):
        raise _unprocessable(t("err.animal_disposed", date=f"{animal.disposal.date:%d.%m.%Y}"))


def make_router(spec: EventSpec) -> APIRouter:
    router = APIRouter(prefix=f"/{spec.path}", tags=[spec.tag])
    writer = Depends(require_roles(*spec.write_roles))
    patch_schema = spec.patch_schema or schemas.partial(
        spec.create_schema, f"{spec.create_schema.__name__}Patch"
    )
    model = spec.model

    def _check_read(user: User) -> None:
        if model.__tablename__ in hidden_journals(user.role):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=t("err.journal_hidden"))

    @router.get("", response_model=list[spec.out_schema], summary=f"Список: {spec.tag}")
    def list_items(
        db: DbSession,
        user: CurrentUser,
        animal_id: int | None = None,
        date_from: dt.date | None = None,
        date_to: dt.date | None = None,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        _check_read(user)
        query = select(model)
        if animal_id is not None:
            query = query.where(model.animal_id == animal_id)
        if date_from is not None:
            query = query.where(model.date >= date_from)
        if date_to is not None:
            query = query.where(model.date <= date_to)
        query = query.order_by(model.date.desc(), model.id.desc()).limit(limit).offset(offset)
        return db.scalars(query).all()

    @router.get("/{item_id}", response_model=spec.out_schema)
    def get_item(item_id: int, db: DbSession, user: CurrentUser):
        _check_read(user)
        return _get_or_404(db, model, item_id, "record")

    @router.post("", response_model=spec.out_schema, status_code=status.HTTP_201_CREATED)
    def create_item(payload: spec.create_schema, db: DbSession, user: User = writer):
        animal = _get_or_404(db, Animal, payload.animal_id, "animal")
        if spec.build:
            obj = spec.build(db, payload, animal, user)
        else:
            obj = model(**payload.model_dump())
        _check_common(spec, obj, animal)
        if spec.validate:
            spec.validate(db, obj, animal)

        db.add(obj)
        db.flush()
        audit.record(db, user, "create", obj, audit.snapshot(obj))
        if spec.after_create:
            spec.after_create(db, obj, user)
        db.commit()
        db.refresh(obj)
        return obj

    @router.patch("/{item_id}", response_model=spec.out_schema)
    def update_item(item_id: int, payload: patch_schema, db: DbSession, user: User = writer):
        obj = _get_or_404(db, model, item_id, "record")
        before = audit.snapshot(obj)
        for key, value in payload.model_dump(exclude_unset=True).items():
            setattr(obj, key, value)
        animal = obj.animal
        _check_common(spec, obj, animal)
        if spec.validate:
            spec.validate(db, obj, animal)

        changes = audit.diff(before, audit.snapshot(obj))
        if changes:
            audit.record(db, user, "update", obj, changes)
        db.commit()
        db.refresh(obj)
        return obj

    @router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_item(item_id: int, db: DbSession, user: User = writer):
        obj = _get_or_404(db, model, item_id, "record")
        audit.record(db, user, "delete", obj, audit.snapshot(obj))
        if spec.after_delete:
            spec.after_delete(db, obj, user)
        db.delete(obj)
        db.commit()

    return router


# ---------- Особенности отдельных журналов ----------


def _build_insemination(
    db: Session, payload: schemas.InseminationCreate, animal: Animal, _user: User
) -> Insemination:
    """Не даём осеменить корову родственным быком (отец, дед по матери…) без явного подтверждения."""
    obj = Insemination(**payload.model_dump(exclude={"allow_related"}))
    if obj.bull_id is None or payload.allow_related:
        return obj
    _get_or_404(db, Bull, obj.bull_id, "bull")
    related = breeding.related_bull(db, animal, obj.bull_id)
    if related is not None and related.risk == "forbidden":
        bull = db.get(Bull, obj.bull_id)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={
                "code": "related_bull",
                "message": t(
                    "err.related_bull",
                    bull=bull.name or bull.code,
                    relation=related.relation,
                    pct=f"{related.inbreeding_pct:g}",
                    animal_id=animal.id,
                ),
                "relation": related.relation,
                "inbreeding_pct": related.inbreeding_pct,
            },
        )
    return obj


def _validate_insemination(db: Session, obj: Insemination, _animal: Animal) -> None:
    if obj.bull_id is not None:
        _get_or_404(db, Bull, obj.bull_id, "bull")
    if obj.ultrasound_date and obj.ultrasound_date < obj.date:
        raise _unprocessable(t("err.ultrasound_before_insemination"))


def _build_calving(db: Session, payload: schemas.CalvingIn, animal: Animal, user: User) -> Calving:
    data = payload.model_dump(exclude={"calf_inv_number", "calf_inzh", "calf_name"})
    calving = Calving(**data)
    if calving.lactation_number is None:
        previous = [c for c in animal.calvings if c.date < calving.date]
        calving.lactation_number = len(previous) + 1

    if payload.calf_inv_number is None:
        return calving
    if calving.calf_id is not None:
        raise _unprocessable(t("err.calf_either"))
    if calving.calf_sex is None:
        raise _unprocessable(t("err.calf_sex_required"))
    taken = select(Animal.id).where(
        Animal.inv_number == payload.calf_inv_number, Animal.status == AnimalStatus.in_herd
    )
    if db.scalar(taken):
        raise HTTPException(status.HTTP_409_CONFLICT, t("err.inv_taken"))

    # Отец — бык из последнего осеменения до отёла
    sire = max(
        (i for i in animal.inseminations if i.date < calving.date and i.bull_id),
        key=lambda i: i.date,
        default=None,
    )
    calf = Animal(
        inv_number=payload.calf_inv_number,
        inzh=payload.calf_inzh,
        name=payload.calf_name,
        sex=calving.calf_sex,
        breed=animal.breed,
        birth_date=calving.date,
        mother_id=animal.id,
        father_id=sire.bull_id if sire else None,
        origin="собственное",
        group_id=_calves_group_id(db),
    )
    db.add(calf)
    db.flush()
    audit.record(db, user, "create", calf, audit.snapshot(calf))
    calving.calf_id = calf.id
    return calving


def _calves_group_id(db: Session) -> int | None:
    return db.scalar(select(HerdGroup.id).where(HerdGroup.name == settings.calves_group_name))


def _validate_calving(db: Session, obj: Calving, animal: Animal) -> None:
    if obj.calf_id is not None:
        calf = _get_or_404(db, Animal, obj.calf_id, "calf")
        if calf.id == animal.id:
            raise _unprocessable(t("err.calf_is_mother"))


def _validate_movement(db: Session, obj: Movement, animal: Animal) -> None:
    _get_or_404(db, HerdGroup, obj.to_group_id, "group")
    if obj.from_group_id is None and obj.id is None:
        obj.from_group_id = animal.group_id
    if obj.from_group_id == obj.to_group_id:
        raise _unprocessable(t("err.already_in_group"))


def _apply_movement(db: Session, obj: Movement, user: User) -> None:
    animal = obj.animal
    latest = max((m.date for m in animal.movements if m.id != obj.id), default=None)
    if latest is None or obj.date >= latest:
        before = audit.snapshot(animal)
        animal.group_id = obj.to_group_id
        audit.record(db, user, "update", animal, audit.diff(before, audit.snapshot(animal)))


def _validate_disposal(db: Session, obj: Disposal, animal: Animal) -> None:
    existing = animal.disposal
    if existing is not None and existing is not obj:
        raise HTTPException(status.HTTP_409_CONFLICT, t("err.disposal_exists"))


def _set_status(db: Session, animal: Animal, new_status: AnimalStatus, user: User) -> None:
    before = audit.snapshot(animal)
    animal.status = new_status
    changes = audit.diff(before, audit.snapshot(animal))
    if changes:
        audit.record(db, user, "update", animal, changes)


def _apply_disposal(db: Session, obj: Disposal, user: User) -> None:
    _set_status(db, obj.animal, DISPOSAL_STATUS[obj.kind], user)


def _revert_disposal(db: Session, obj: Disposal, user: User) -> None:
    _set_status(db, obj.animal, AnimalStatus.in_herd, user)


SPECS = [
    EventSpec(
        model=Insemination,
        path="inseminations",
        tag="Осеменения",
        create_schema=schemas.InseminationCreate,
        out_schema=schemas.InseminationOut,
        patch_schema=schemas.partial(schemas.InseminationIn, "InseminationPatch"),
        female_only=True,
        build=_build_insemination,
        validate=_validate_insemination,
        write_roles=WRITE_ROLES["inseminations"],
    ),
    EventSpec(
        model=Calving,
        path="calvings",
        tag="Отёлы",
        create_schema=schemas.CalvingIn,
        out_schema=schemas.CalvingOut,
        patch_schema=schemas.CalvingPatch,
        female_only=True,
        build=_build_calving,
        validate=_validate_calving,
        write_roles=WRITE_ROLES["calvings"],
    ),
    EventSpec(
        model=MilkTest,
        path="milk-tests",
        tag="Контрольные дойки",
        create_schema=schemas.MilkTestIn,
        out_schema=schemas.MilkTestOut,
        female_only=True,
        write_roles=WRITE_ROLES["milk_tests"],
    ),
    EventSpec(
        model=Treatment,
        path="treatments",
        tag="Ветжурнал (лечение)",
        create_schema=schemas.TreatmentIn,
        out_schema=schemas.TreatmentOut,
        write_roles=WRITE_ROLES["treatments"],
    ),
    EventSpec(
        model=VetEvent,
        path="vet-events",
        tag="Ветмероприятия",
        create_schema=schemas.VetEventIn,
        out_schema=schemas.VetEventOut,
        write_roles=WRITE_ROLES["vet_events"],
    ),
    EventSpec(
        model=Movement,
        path="movements",
        tag="Перемещения",
        create_schema=schemas.MovementIn,
        out_schema=schemas.MovementOut,
        validate=_validate_movement,
        after_create=_apply_movement,
        write_roles=WRITE_ROLES["movements"],
    ),
    EventSpec(
        model=Disposal,
        path="disposals",
        tag="Выбытие",
        create_schema=schemas.DisposalIn,
        out_schema=schemas.DisposalOut,
        allowed_after_disposal=True,
        validate=_validate_disposal,
        after_create=_apply_disposal,
        after_delete=_revert_disposal,
        write_roles=WRITE_ROLES["disposals"],
    ),
]

routers = [make_router(spec) for spec in SPECS]
