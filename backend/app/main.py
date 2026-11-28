from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from app import i18n
from app import models  # noqa: F401  (регистрирует таблицы в metadata)
from app.config import settings
from app.db import Base, engine
from app.routers import analytics, animals, auth, breeding, events, herd, imports, public, reference


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Для прототипа таблицы создаются при старте. Для пилота — миграции Alembic.
    Base.metadata.create_all(engine)
    yield


app = FastAPI(
    title="Цифровой паспорт КРС",
    description="Единый паспорт животного, картина по стаду и журнал изменений.",
    version="0.1.0",
    lifespan=lifespan,
)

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
app.include_router(public.api_router, prefix=API_PREFIX)
app.include_router(public.page_router)


@app.get("/", include_in_schema=False)
def root():
    # Пока нет фронтенда, главная страница ведёт в документацию API
    return RedirectResponse("/docs")


@app.get("/api/health", tags=["Служебное"])
def health():
    return {"status": "ok"}
