from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select

from app.models import AuditLog, Role, User
from app.permissions import AUDIT_READ_ROLES
from app.schemas import AuditOut, TokenOut, UserIn, UserOut
from app.i18n import t
from app.security import (
    CurrentUser,
    DbSession,
    create_access_token,
    hash_password,
    require_roles,
    verify_password,
)

router = APIRouter(tags=["Пользователи и журнал"])


@router.post("/auth/token", response_model=TokenOut, summary="Вход: логин и пароль → токен")
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession):
    user = db.scalars(select(User).where(User.username == form.username)).first()
    if user is None or not user.is_active or not verify_password(form.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, t("err.bad_credentials"))
    return TokenOut(access_token=create_access_token(user), user=UserOut.model_validate(user))


@router.get("/auth/me", response_model=UserOut)
def me(user: CurrentUser):
    return user


@router.get("/users", response_model=list[UserOut], dependencies=[Depends(require_roles())])
def list_users(db: DbSession):
    return db.scalars(select(User).order_by(User.username)).all()


@router.post(
    "/users",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles())],
)
def create_user(payload: UserIn, db: DbSession):
    if db.scalar(select(User.id).where(User.username == payload.username)):
        raise HTTPException(status.HTTP_409_CONFLICT, t("err.username_taken"))
    user = User(
        username=payload.username,
        full_name=payload.full_name,
        role=payload.role,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    return user


@router.get(
    "/audit",
    response_model=list[AuditOut],
    summary="Журнал изменений: кто, когда и что внёс",
    dependencies=[Depends(require_roles(*AUDIT_READ_ROLES))],
)
def list_audit(
    db: DbSession,
    animal_id: int | None = None,
    entity: str | None = None,
    user_id: int | None = None,
    role: Role | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    query = select(AuditLog)
    if animal_id is not None:
        query = query.where(AuditLog.animal_id == animal_id)
    if entity:
        query = query.where(AuditLog.entity == entity)
    if user_id is not None:
        query = query.where(AuditLog.user_id == user_id)
    if role is not None:
        query = query.where(AuditLog.user_role == role.value)
    query = query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).offset(offset)
    return db.scalars(query).all()
