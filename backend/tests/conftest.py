import os

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["DEMO_PASSWORD"] = "test-password"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import Seeder  # noqa: E402

PASSWORD = "test-password"


@pytest.fixture()
def client():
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
