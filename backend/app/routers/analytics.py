import datetime as dt
from typing import Annotated

from app import cache
from fastapi import APIRouter, Query

from app.routers.herd import AsOf
from app.schemas import AnalyticsOverview, MastitisRiskReport, RepeatBreedersReport, ReproductionReport
from app.security import CurrentUser, DbSession
from app.services import analytics
from app.services.herd_logic import data_as_of

router = APIRouter(prefix="/analytics", tags=["Аналитика"])


@router.get(
    "/overview",
    response_model=AnalyticsOverview,
    summary="Главное для руководителя: показатели воспроизводства, риски и выводы",
)
def overview(db: DbSession, _user: CurrentUser, as_of: AsOf = None):
    day = as_of or data_as_of(db)
    return cache.cached(db, "an.overview", (day,), lambda: analytics.overview(db, day))


@router.get(
    "/reproduction",
    response_model=ReproductionReport,
    summary="Результативность осеменений: по технику, быку, способу, болезням, номеру осеменения…",
)
def reproduction(
    db: DbSession,
    _user: CurrentUser,
    as_of: AsOf = None,
    date_from: Annotated[dt.date | None, Query(description="Осеменения с этой даты")] = None,
    date_to: Annotated[dt.date | None, Query(description="Осеменения по эту дату")] = None,
):
    day = as_of or data_as_of(db)
    return cache.cached(db, "an.repro", (day, date_from, date_to), lambda: analytics.reproduction(db, day, date_from, date_to))


@router.get(
    "/repeat-breeders",
    response_model=RepeatBreedersReport,
    summary="Коровы с несколькими неудачными осеменениями подряд",
)
def repeat_breeders(
    db: DbSession,
    _user: CurrentUser,
    as_of: AsOf = None,
    min_failures: Annotated[int, Query(ge=1, le=20)] = 3,
):
    day = as_of or data_as_of(db)
    return cache.cached(db, "an.repeat", (day, min_failures), lambda: analytics.repeat_breeders(db, day, min_failures))


@router.get(
    "/mastitis-risk",
    response_model=MastitisRiskReport,
    summary="Ранний риск мастита по соматическим клеткам контрольной дойки",
)
def mastitis_risk(db: DbSession, _user: CurrentUser, as_of: AsOf = None):
    day = as_of or data_as_of(db)
    return cache.cached(db, "an.mastitis", (day,), lambda: analytics.mastitis_risk(db, day))
