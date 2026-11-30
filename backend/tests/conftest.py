import os

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["DEMO_PASSWORD"] = "test-password"
# в тестах отчёты не прогреваются фоном: общая in-memory база одна на процесс
os.environ["WARM_CACHE"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings, settings  # noqa: E402

# Тесты не зависят от локального backend/.env (AS_OF_DATE, PUBLIC_BASE_URL и т. п.):
# всё, что не задано выше через окружение, возвращаем к значениям по умолчанию.
for _name, _field in Settings.model_fields.items():
    if _name.upper() not in os.environ:
        setattr(settings, _name, _field.get_default(call_default_factory=True))

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import Seeder  # noqa: E402
from app import cache  # noqa: E402

PASSWORD = "test-password"


@pytest.fixture()
def client():
    cache.clear()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seeder = Seeder(db)
        seeder.reference()
        seeder.herd()
        db.commit()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def login(client):
    tokens: dict[str, dict] = {}

    def _headers(username: str) -> dict:
        if username not in tokens:
            response = client.post(
                "/api/auth/token", data={"username": username, "password": PASSWORD}
            )
            assert response.status_code == 200, response.text
            tokens[username] = {"Authorization": f"Bearer {response.json()['access_token']}"}
        return tokens[username]

    return _headers
