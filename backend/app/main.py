import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError

from app import i18n
from app.i18n import t
from app import models  # noqa: F401  (регистрирует таблицы в metadata)
from app.config import settings
from app.db import Base, engine
from app.security import DbSession
from app.routers import analytics, animals, assistant, auth, breeding, events, herd, imports, public, reference


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Для прототипа таблицы создаются при старте. Для пилота — миграции Alembic.
    Base.metadata.create_all(engine)
    schedule_warm_cache()
    yield


_warm_running = threading.Lock()
_warm_pending = threading.Event()


def schedule_warm_cache() -> None:
    """Пересчитать отчёты в фоне (при старте и после каждой записи), если ещё не считаются."""
    if not settings.warm_cache:
        return
    _warm_pending.set()
    if _warm_running.acquire(blocking=False):
        threading.Thread(target=_warm_loop, name="warm-cache", daemon=True).start()


def _warm_loop() -> None:
    try:
        while _warm_pending.is_set():  # пока считали, могла прийти ещё одна запись — считаем заново
            _warm_pending.clear()
            _warm_cache()
    finally:
        _warm_running.release()


def _warm_cache() -> None:
    """Посчитать главные отчёты заранее, чтобы первый вход руководителя не ждал 10–20 секунд."""
    from app.db import SessionLocal
    from app.routers import analytics as an_router
    from app.routers import herd as herd_router

    db = SessionLocal()
    try:
        herd_router.summary(db, None, None)
        herd_router.milk_withdrawal(db, None, None)
        herd_router.tasks(db, None, None, 14)
        herd_router.tasks(db, None, None, 30)
        herd_router.incomplete(db, None, None, None, None, False, 200, 0)
        an_router.overview(db, None, None)
        an_router.mastitis_risk(db, None, None)
        an_router.repeat_breeders(db, None, None, 3)
    except Exception:  # пустая база или ошибка данных — отчёты посчитаются при первом запросе
        logger.info("Кэш отчётов не прогрет при старте", exc_info=True)
    finally:
        db.close()


app = FastAPI(
    title="Цифровой паспорт КРС",
    description="Единый паспорт животного, картина по стаду и журнал изменений.",
    version="0.1.0",
    lifespan=lifespan,
)

logger = logging.getLogger("app")


def _is_unique_violation(exc: IntegrityError) -> bool:
    # PostgreSQL: SQLSTATE 23505; SQLite: «UNIQUE constraint failed»
    return getattr(exc.orig, "sqlstate", None) == "23505" or "unique" in str(exc.orig).lower()


@app.middleware("http")
async def rewarm_after_write(request: Request, call_next):
    """После успешной записи отчёты по стаду устарели: пересчитываем их в фоне,
    чтобы следующий вход руководителя открылся сразу, а не через 5 секунд."""
    response = await call_next(request)
    if (
        request.method in ("POST", "PATCH", "PUT", "DELETE")
        and response.status_code < 400
        and request.url.path.startswith("/api/")
        and not request.url.path.startswith(("/api/auth", "/api/assistant"))
    ):
        schedule_warm_cache()
    return response


@app.exception_handler(IntegrityError)
async def integrity_error(_request: Request, exc: IntegrityError):
    """Повторная запись (та же корова и дата) — это ошибка пользователя, а не сервера: отвечаем 409."""
    key = "err.duplicate_record" if _is_unique_violation(exc) else "err.conflict"
    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": t(key)})


# Регистрируется раньше CORS, поэтому оказывается внутри него: даже при непредвиденной
# ошибке ответ 500 уходит с CORS-заголовками, и браузер видит текст, а не «CORS error».
@app.middleware("http")
async def unexpected_errors(request: Request, call_next):
    try:
        return await call_next(request)
    except Exception:
        logger.exception("Необработанная ошибка: %s %s", request.method, request.url.path)
        return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content={"detail": t("err.internal")})


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Language", "Content-Disposition"],
)


@app.middleware("http")
async def language(request: Request, call_next):
    """Язык ответа: ?lang=kk|ru, иначе Accept-Language, иначе русский."""
    code = i18n.resolve(request.query_params.get("lang"), request.headers.get("accept-language"))
    token = i18n.set_lang(code)
    try:
        response = await call_next(request)
    finally:
        i18n.reset(token)
    response.headers["Content-Language"] = code
    vary = response.headers.get("Vary")
    response.headers["Vary"] = f"{vary}, Accept-Language" if vary else "Accept-Language"
    return response

API_PREFIX = "/api"
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(animals.router, prefix=API_PREFIX)
app.include_router(reference.router, prefix=API_PREFIX)
for router in events.routers:
    app.include_router(router, prefix=API_PREFIX)
app.include_router(herd.router, prefix=API_PREFIX)
app.include_router(analytics.router, prefix=API_PREFIX)
app.include_router(breeding.router, prefix=API_PREFIX)
app.include_router(imports.router, prefix=API_PREFIX)
app.include_router(assistant.router, prefix=API_PREFIX)
app.include_router(public.api_router, prefix=API_PREFIX)
app.include_router(public.page_router)


@app.get("/", include_in_schema=False)
def root():
    # Интерфейс — отдельное приложение (frontend/), на адресе API открываем документацию
    return RedirectResponse("/docs")


@app.get("/api/meta", tags=["Служебное"])
def meta(db: DbSession):
    """Дата «сегодня» для отчётов. Если она закреплена (AS_OF_DATE), интерфейс подставляет её в формы."""
    from app.services.herd_logic import data_as_of

    return {"as_of": data_as_of(db), "as_of_fixed": settings.as_of_date is not None}


@app.get("/api/health", tags=["Служебное"])
def health():
    return {"status": "ok"}
