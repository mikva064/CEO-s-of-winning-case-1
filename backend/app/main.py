import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError

from app import i18n
from app.i18n import t
from app import models  # noqa: F401  (регистрирует таблицы в metadata)
from app.config import settings
from app.db import Base, engine
from app.routers import analytics, animals, assistant, auth, breeding, events, herd, imports, public, reference


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Для прототипа таблицы создаются при старте. Для пилота — миграции Alembic.
    Base.metadata.create_all(engine)
    if settings.warm_cache:
        from app.services import warmup

        warmup.start_in_background()
    yield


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


@app.get("/api/health", tags=["Служебное"])
def health():
    return {"status": "ok"}


def serve_frontend(application: FastAPI, dist: Path) -> None:
    """Демо-стенд: интерфейс и API по одному адресу. Файлы сборки отдаются как есть,
    остальные пути (/herd, /a/1001 …) — index.html, дальше маршрутизирует сам интерфейс."""
    dist = dist.resolve()
    application.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False), name="assets")

    @application.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("api/"):
            raise HTTPException(status.HTTP_404_NOT_FOUND)
        file = (dist / path).resolve()
        if path and file.is_file() and file.is_relative_to(dist):
            return FileResponse(file)
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})


if settings.frontend_dist and (Path(settings.frontend_dist) / "index.html").is_file():
    serve_frontend(app, Path(settings.frontend_dist))
else:

    @app.get("/", include_in_schema=False)
    def root():
        # Интерфейс — отдельное приложение (frontend/), на адресе API открываем документацию
        return RedirectResponse("/docs")
