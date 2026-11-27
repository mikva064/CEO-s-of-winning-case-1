from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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
)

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


@app.get("/api/health", tags=["Служебное"])
def health():
    return {"status": "ok"}
