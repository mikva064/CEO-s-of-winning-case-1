import datetime as dt
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app import audit
from app.models import Animal, AnimalStatus, AuditLog, Bull, HerdGroup, Sex, User
from app.permissions import WRITE_ROLES
from app.schemas import (
    AnimalCard,
    AnimalIn,
    AnimalOut,
    AnimalPage,
    AnimalPatch,
    PassportOut,
    ScanCandidate,
    ScanResult,
)
from app.permissions import hidden_journals
from app.security import CurrentUser, DbSession, require_roles
from app.services import herd_logic
from app.services import passport as passport_service
from app.services import passport_pdf, passport_token
from app.services import scan as scan_service
from app.services.completeness import DataWindow, find_issues
from app.services.herd_logic import data_as_of
from app.i18n import t

router = APIRouter(prefix="/animals", tags=["Животные"])
writer = Depends(require_roles(*WRITE_ROLES["animals"]))


def _get_animal(db: Session, animal_id: int) -> Animal:
    animal = db.get(Animal, animal_id)
    if animal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("err.not_found.animal"))
    return animal


def _validate_links(db: Session, animal: Animal) -> None:
    if animal.mother_id is not None:
        mother = db.get(Animal, animal.mother_id)
        if mother is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("err.mother_not_found"))
        if mother.sex != Sex.female or mother.id == animal.id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("err.mother_not_female"))
        if animal.birth_date and mother.birth_date and mother.birth_date >= animal.birth_date:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("err.mother_younger"))
    if animal.father_id is not None and db.get(Bull, animal.father_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("err.not_found.bull"))
    if animal.group_id is not None and db.get(HerdGroup, animal.group_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("err.not_found.group"))
    if animal.birth_date and animal.birth_date > dt.date.today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("err.birth_in_future"))


def _check_unique(db: Session, animal: Animal) -> None:
    """ИНЖ уникален навсегда, инвентарный номер — только среди животных в стаде."""
    others = select(Animal.id).where(Animal.id != (animal.id or 0))
    if animal.inzh and db.scalar(others.where(Animal.inzh == animal.inzh)):
        raise HTTPException(status.HTTP_409_CONFLICT, t("err.inzh_exists"))
    if animal.status == AnimalStatus.in_herd and db.scalar(
        others.where(
            Animal.inv_number == animal.inv_number, Animal.status == AnimalStatus.in_herd
        )
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, t("err.inv_taken"))


@router.get("", response_model=AnimalPage, summary="Поиск по реестру")
def list_animals(
    db: DbSession,
    _user: CurrentUser,
    q: Annotated[str | None, Query(description="Инв. №, ИНЖ или кличка")] = None,
    group_id: int | None = None,
    status_: Annotated[AnimalStatus | None, Query(alias="status")] = None,
    sex: Sex | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    query = select(Animal)
    if q:
        text = q.strip()
        conditions = [Animal.inzh.ilike(f"%{text}%"), Animal.name.ilike(f"%{text}%")]
        if text.isdigit():
            conditions.append(Animal.inv_number == int(text))
        query = query.where(or_(*conditions))
    if group_id is not None:
        query = query.where(Animal.group_id == group_id)
    if status_ is not None:
        query = query.where(Animal.status == status_)
    if sex is not None:
        query = query.where(Animal.sex == sex)

    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(
        query.options(selectinload(Animal.group)).order_by(Animal.inv_number).limit(limit).offset(offset)
    ).all()
    return AnimalPage(total=total or 0, items=items)


@router.get("/lookup/{number}", response_model=AnimalOut, summary="Найти по инв. № или ИНЖ (для QR/бирки)")
def lookup(number: str, db: DbSession, _user: CurrentUser):
    condition = Animal.inzh == number.strip().upper()
    if number.isdigit():
        condition = or_(condition, Animal.inv_number == int(number))
    # Номер мог принадлежать нескольким животным по очереди: сначала тот, кто сейчас в стаде
    query = select(Animal).where(condition).order_by(
        (Animal.status == AnimalStatus.in_herd).desc(), Animal.id.desc()
    )
    animal = db.scalars(query.limit(1)).first()
    if animal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("err.not_found.animal"))
    return animal


@router.get("/scan", response_model=ScanResult, summary="Найти животное по тексту с бирки (камера)")
def scan(
    db: DbSession,
    _user: CurrentUser,
    text: Annotated[str, Query(min_length=1, max_length=200, description="Что распознала камера, как есть")],
    limit: Annotated[int, Query(ge=1, le=10)] = 3,
):
    """Исправляет типичные ошибки распознавания (O→0, I→1, B→8…), понимает ИНЖ целиком,
    хвост ИНЖ и инвентарный номер. Возвращает кандидатов по убыванию уверенности:
    при одном уверенном — можно сразу открывать, иначе дать человеку выбрать."""
    matches, digits = scan_service.find_candidates(db, text, limit)
    as_of = data_as_of(db)
    window = DataWindow.load(db)
    candidates = []
    for match in matches:
        animal = passport_service.load_animal(db, match.animal.id)
        candidates.append(
            ScanCandidate(
                match=match.kind,
                confidence=match.confidence,
                card=AnimalCard(
                    animal=AnimalOut.model_validate(animal),
                    repro_state=herd_logic.repro_state(animal),
                    expected_calving_date=herd_logic.expected_calving_date(animal),
                    milk_withdrawal_until=herd_logic.active_withdrawal_until(animal, as_of),
                    issues_count=len(find_issues(animal, as_of, window)),
                    last_events=passport_service.build_timeline(animal)[:3],
                ),
            )
        )
    return ScanResult(text=text, digits=digits, candidates=candidates)


@router.get("/{animal_id}", response_model=AnimalOut)
def get_animal(animal_id: int, db: DbSession, _user: CurrentUser):
    return _get_animal(db, animal_id)


@router.get("/{animal_id}/passport", response_model=PassportOut, summary="Паспорт: вся история животного")
def get_passport(
    animal_id: int,
    db: DbSession,
    user: CurrentUser,
    as_of: Annotated[dt.date | None, Query(description="На какую дату считать (по умолчанию — дата актуальности данных)")] = None,
):
    animal = passport_service.load_animal(db, animal_id)
    if animal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("err.not_found.animal"))
    passport = passport_service.build_passport(db, animal, as_of)
    return passport_service.hide_for_role(passport, hidden_journals(user.role))


@router.get(
    "/{animal_id}/passport.pdf",
    summary="PDF паспорта для ветконтроля и продажи (с QR-кодом проверки подлинности)",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}, "description": "PDF-документ"}},
)
def get_passport_pdf(animal_id: int, db: DbSession, user: CurrentUser):
    """Каждая выдача записывается в журнал изменений (кто и когда выдал документ).
    QR-код ведёт на `/verify/<код>`: страница без входа в систему покажет,
    выдавался ли документ и вносились ли записи после печати."""
    animal = passport_service.load_animal(db, animal_id)
    if animal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("err.not_found.animal"))
    passport = passport_service.build_passport(db, animal)
    issued_at = dt.datetime.now(dt.UTC)
    digest = passport_token.content_digest(passport)
    token = passport_token.issue(animal.id, digest, issued_at)
    url = passport_token.verify_url(token)
    try:
        pdf = passport_pdf.render(
            passport, animal, token=token, verify_url=url, issued_at=issued_at, issued_by=user.full_name
        )
    except passport_pdf.FontNotFound as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, t("err.pdf_font")) from error

    db.add(AuditLog(
        user_id=user.id,
        user_name=user.full_name,
        user_role=user.role.value,
        action="export",
        entity="passport_pdf",
        entity_id=animal.id,
        animal_id=animal.id,
        changes={"token": token, "digest": digest, "as_of": passport.as_of.isoformat()},
    ))
    db.commit()

    filename = f"passport_{animal.inzh or animal.inv_number}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.post("", response_model=AnimalOut, status_code=status.HTTP_201_CREATED)
def create_animal(payload: AnimalIn, db: DbSession, user: User = writer):
    animal = Animal(**payload.model_dump(), status=AnimalStatus.in_herd)
    if animal.inzh:
        animal.inzh = animal.inzh.strip().upper()
    _check_unique(db, animal)
    _validate_links(db, animal)
    db.add(animal)
    db.flush()
    audit.record(db, user, "create", animal, audit.snapshot(animal))
    db.commit()
    db.refresh(animal)
    return animal


@router.patch("/{animal_id}", response_model=AnimalOut, summary="Исправить данные реестра")
def update_animal(animal_id: int, payload: AnimalPatch, db: DbSession, user: User = writer):
    """Группа и статус здесь не меняются: для этого есть перемещение и выбытие."""
    animal = _get_animal(db, animal_id)
    before = audit.snapshot(animal)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(animal, key, value)
    if animal.inzh:
        animal.inzh = animal.inzh.strip().upper()
    _check_unique(db, animal)
    _validate_links(db, animal)
    changes = audit.diff(before, audit.snapshot(animal))
    if changes:
        audit.record(db, user, "update", animal, changes)
    db.commit()
    db.refresh(animal)
    return animal
