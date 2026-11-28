"""Справочники: производственные группы и быки."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select

from app import audit
from app.models import Bull, HerdGroup, User
from app.permissions import WRITE_ROLES
from app.schemas import BullIn, BullOut, GroupIn, GroupOut
from app.security import CurrentUser, DbSession, require_roles
from app.i18n import t

router = APIRouter(tags=["Справочники"])


@router.get("/groups", response_model=list[GroupOut])
def list_groups(db: DbSession, _user: CurrentUser):
    return db.scalars(select(HerdGroup).order_by(HerdGroup.name)).all()


@router.post("/groups", response_model=GroupOut, status_code=status.HTTP_201_CREATED)
def create_group(
    payload: GroupIn,
    db: DbSession,
    user: User = Depends(require_roles(*WRITE_ROLES["groups"])),
):
    if db.scalar(select(HerdGroup.id).where(HerdGroup.name == payload.name)):
        raise HTTPException(status.HTTP_409_CONFLICT, t("err.group_exists"))
    group = HerdGroup(**payload.model_dump())
    db.add(group)
    db.flush()
    audit.record(db, user, "create", group, audit.snapshot(group))
    db.commit()
    return group


@router.get("/bulls", response_model=list[BullOut])
def list_bulls(
    db: DbSession,
    _user: CurrentUser,
    q: Annotated[str | None, Query(description="Код или кличка")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
):
    query = select(Bull).order_by(Bull.code).limit(limit)
    if q:
        query = query.where(or_(Bull.code.ilike(f"%{q}%"), Bull.name.ilike(f"%{q}%")))
    return db.scalars(query).all()


@router.post("/bulls", response_model=BullOut, status_code=status.HTTP_201_CREATED)
def create_bull(
    payload: BullIn,
    db: DbSession,
    user: User = Depends(require_roles(*WRITE_ROLES["bulls"])),
):
    if db.scalar(select(Bull.id).where(Bull.code == payload.code)):
        raise HTTPException(status.HTTP_409_CONFLICT, t("err.bull_exists"))
    bull = Bull(**payload.model_dump())
    db.add(bull)
    db.flush()
    audit.record(db, user, "create", bull, audit.snapshot(bull))
    db.commit()
    return bull
