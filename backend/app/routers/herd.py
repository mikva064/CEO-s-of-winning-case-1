import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Query

from app.schemas import HerdSummary, IncompletePage, MilkTrend, TaskItem, WithdrawalItem
from app.security import CurrentUser, DbSession
from app.services import herd as herd_service
from app.services.herd_logic import data_as_of

router = APIRouter(prefix="/herd", tags=["Картина по стаду"])

AsOf = Annotated[
    dt.date | None,
    Query(description="Дата, на которую строится отчёт. По умолчанию — дата актуальности данных"),
]


@router.get("/summary", response_model=HerdSummary, summary="Сводка: группы, состояние, неполные истории")
def summary(db: DbSession, _user: CurrentUser, as_of: AsOf = None):
    return herd_service.summary(db, as_of or data_as_of(db))


@router.get("/incomplete", response_model=IncompletePage, summary="Животные с неполной историей")
def incomplete(
    db: DbSession,
    _user: CurrentUser,
    as_of: AsOf = None,
    code: Annotated[str | None, Query(description="Только замечания с этим кодом, например milk_test_gap")] = None,
    group_id: int | None = None,
    include_disposed: bool = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return herd_service.incomplete(
        db,
        as_of or data_as_of(db),
        code=code,
        group_id=group_id,
        include_disposed=include_disposed,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/milk-withdrawal",
    response_model=list[WithdrawalItem],
    summary="Молоко не сдавать: коровы в сроке ожидания после лечения",
)
def milk_withdrawal(db: DbSession, _user: CurrentUser, as_of: AsOf = None):
    return herd_service.milk_withdrawal(db, as_of or data_as_of(db))


@router.get("/tasks", response_model=list[TaskItem], summary="Задачи на ближайшие дни")
def tasks(
    db: DbSession,
    _user: CurrentUser,
    as_of: AsOf = None,
    horizon_days: Annotated[int, Query(ge=0, le=90)] = 14,
):
    return herd_service.tasks(db, as_of or data_as_of(db), horizon_days)


@router.get("/milk-trend", response_model=MilkTrend, summary="Удой и соматика по месяцам")
def milk_trend(
    db: DbSession,
    _user: CurrentUser,
    as_of: AsOf = None,
    months: Annotated[int | None, Query(ge=1, le=240, description="Только последние N месяцев")] = None,
):
    return herd_service.milk_trend(db, as_of or data_as_of(db), months)
