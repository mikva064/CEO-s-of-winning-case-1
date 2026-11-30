from app import cache
from fastapi import APIRouter, HTTPException, status

from app.models import Animal
from app.routers.herd import AsOf
from app.schemas import BreedingPlan, BullAdvice, InbreedingReport
from app.security import CurrentUser, DbSession
from app.services import breeding
from app.services.herd_logic import data_as_of
from app.i18n import t

router = APIRouter(prefix="/breeding", tags=["Подбор быка"])


@router.get(
    "/animals/{animal_id}/bulls",
    response_model=BullAdvice,
    summary="Каких быков можно и нельзя использовать для этой коровы",
)
def bulls_for_animal(animal_id: int, db: DbSession, _user: CurrentUser):
    """Все быки каталога: родство с коровой и инбридинг телёнка, стельность от быка на ферме,
    удой его дочерей в первую лактацию. Первыми — рекомендуемые, в конце — запрещённые."""
    animal = db.get(Animal, animal_id)
    if animal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("err.not_found.animal"))
    return breeding.advice(db, animal)


@router.get("/plan", response_model=BreedingPlan, summary="План осеменения: кого пора осеменять и каким быком")
def plan(db: DbSession, _user: CurrentUser, as_of: AsOf = None):
    """Тёлки старше 13 месяцев и коровы через 45+ дней после отёла, которые не стельные и не ждут УЗИ."""
    day = as_of or data_as_of(db)
    return cache.cached(db, "br.plan", (day,), lambda: breeding.plan(db, day))


@router.get(
    "/inbreeding",
    response_model=InbreedingReport,
    summary="Родственные осеменения в истории и инбредные животные",
)
def inbreeding_report(db: DbSession, _user: CurrentUser, as_of: AsOf = None):
    day = as_of or data_as_of(db)
    return cache.cached(db, "br.history", (day,), lambda: breeding.history(db, day))
