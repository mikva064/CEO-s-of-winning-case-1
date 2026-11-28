"""Замечания фронтенда к API (frontend/API.md, 28.11.2026)."""

import datetime as dt

import pytest

from app.config import settings
from app.main import app
from tests.test_api import ago, find_animal


def issues_of(client, headers, animal_id: int, code: str) -> list[dict]:
    passport = client.get(f"/api/animals/{animal_id}/passport", headers=headers).json()
    return [i for i in passport["issues"] if i["code"] == code]


# 1. Повторная запись → 409 с понятным текстом, а не 500


def test_duplicate_milk_test_is_409(client, login):
    headers = login("operator")
    cow = find_animal(client, headers, 1001)
    record = {"animal_id": cow["id"], "date": ago(2), "milk_kg": 30.5}
    assert client.post("/api/milk-tests", json=record, headers=headers).status_code == 201

    again = client.post(
        "/api/milk-tests", json=record, headers={**headers, "Origin": "http://localhost:5173"}
    )
    assert again.status_code == 409
    assert "уже есть" in again.json()["detail"]
    # Браузер должен увидеть текст ошибки, а не «CORS error»
    assert again.headers["access-control-allow-origin"] == "http://localhost:5173"

    kk = client.post("/api/milk-tests?lang=kk", json=record, headers=headers)
    assert kk.status_code == 409
    assert "жазба бар" in kk.json()["detail"]

    # После ошибки сессия не «залипает»: следующая запись проходит
    record["date"] = ago(3)
    assert client.post("/api/milk-tests", json=record, headers=headers).status_code == 201


def test_unexpected_error_keeps_cors_headers(client, monkeypatch):
    @app.get("/api/_boom", include_in_schema=False)
    def boom():
        raise RuntimeError("boom")

    try:
        response = client.get("/api/_boom", headers={"Origin": "http://localhost:5173"})
    finally:
        app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) != "/api/_boom"]
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "ошибка сервера" in response.json()["detail"]


# 2. «Сегодня» можно закрепить настройкой


def test_as_of_date_can_be_pinned(client, login, monkeypatch):
    headers = login("manager")
    natural = client.get("/api/herd/summary", headers=headers).json()["as_of"]
    monkeypatch.setattr(settings, "as_of_date", dt.date(2024, 1, 15))
    assert client.get("/api/herd/summary", headers=headers).json()["as_of"] == "2024-01-15"
    monkeypatch.setattr(settings, "as_of_date", None)
    assert client.get("/api/herd/summary", headers=headers).json()["as_of"] == natural


# 3. Отчёт об импорте виден руководителю


@pytest.mark.parametrize(("role", "allowed"), [("manager", True), ("admin", True), ("zootech", False), ("vet", False)])
def test_import_report_access(client, login, role, allowed):
    status = client.get("/api/import/last", headers=login(role)).status_code
    # В тестовой базе импорта не было: 404 значит «доступ есть, отчёта нет»
    assert (status == 404) if allowed else (status == 403)


# 4. Динамика удоя по месяцам


def test_milk_trend(client, login):
    data = client.get("/api/herd/milk-trend", headers=login("manager")).json()
    months = [m["month"] for m in data["months"]]
    assert months == sorted(months) and len(set(months)) == len(months)
    # Месяцы идут подряд, без пропусков
    for prev, cur in zip(months, months[1:]):
        y, m = map(int, prev.split("-"))
        assert cur == (f"{y + 1}-01" if m == 12 else f"{y}-{m + 1:02d}")
    with_lab = [m for m in data["months"] if m["lab_tests"]]
    assert with_lab and all(0 <= m["high_scc_share"] <= 100 for m in with_lab)
    assert all(m["avg_scc"] is None for m in data["months"] if not m["lab_tests"])
    assert data["scc_threshold"] == 200

    last3 = client.get("/api/herd/milk-trend?months=3", headers=login("operator")).json()["months"]
    assert [m["month"] for m in last3] == months[-3:]


def test_milk_trend_marks_months_without_lab(client, login):
    headers = login("operator")
    cow = find_animal(client, headers, 1001)
    first = client.get("/api/herd/milk-trend", headers=headers).json()["months"][0]["month"]
    # Дойка без лаборатории за 2 месяца до остальных данных: между ними месяц совсем без доек
    y, m = map(int, first.split("-"))
    m -= 2
    if m < 1:
        y, m = y - 1, m + 12
    day = dt.date(y, m, 10)
    response = client.post(
        "/api/milk-tests", json={"animal_id": cow["id"], "date": day.isoformat(), "milk_kg": 31}, headers=headers
    )
    assert response.status_code == 201, response.text
    data = client.get("/api/herd/milk-trend", headers=login("manager")).json()
    gap = f"{y + 1}-01" if m == 12 else f"{y}-{m + 1:02d}"
    assert data["months_without_lab"][0] == f"{y}-{m:02d}"
    assert gap in data["months_without_tests"]


# 5. Положительные исследования и задвоенные записи в замечаниях паспорта


def test_positive_test_is_an_issue(client, login):
    vet = login("vet")
    cow = find_animal(client, vet, 1002)
    assert issues_of(client, vet, cow["id"], "positive_test") == []

    event = {"animal_id": cow["id"], "date": ago(40), "event": "Исследование на лейкоз", "result": "положительно"}
    assert client.post("/api/vet-events", json=event, headers=vet).status_code == 201
    [issue] = issues_of(client, vet, cow["id"], "positive_test")
    assert issue["severity"] == "error"
    assert "Исследование на лейкоз" in issue["message"]

    # Лейкоз не проходит: «позже отрицательно» — повод перепроверить, а не снять замечание
    retest = {**event, "date": ago(10), "result": "отрицательно"}
    assert client.post("/api/vet-events", json=retest, headers=vet).status_code == 201
    [issue] = issues_of(client, vet, cow["id"], "positive_test")
    assert "повторный анализ" in issue["message"]

    summary = client.get("/api/herd/summary", headers=login("manager")).json()
    assert summary["issues_by_code"]["positive_test"] == 1
    listed = client.get("/api/herd/incomplete", params={"code": "positive_test"}, headers=vet).json()
    assert [i["animal"]["id"] for i in listed["items"]] == [cow["id"]]


def test_negative_results_are_not_issues(client, login):
    vet = login("vet")
    cow = find_animal(client, vet, 1002)
    for result in ("отрицательно", None):
        event = {"animal_id": cow["id"], "date": ago(30), "event": "Туберкулинизация", "result": result}
        assert client.post("/api/vet-events", json=event, headers=vet).status_code == 201
    assert issues_of(client, vet, cow["id"], "positive_test") == []


def test_duplicate_records_are_an_issue(client, login):
    vet = login("vet")
    cow = find_animal(client, vet, 1002)
    assert issues_of(client, vet, cow["id"], "duplicate_record") == []

    event = {"animal_id": cow["id"], "date": ago(20), "event": "Вакцинация против ящура"}
    for _ in range(2):
        assert client.post("/api/vet-events", json=event, headers=vet).status_code == 201
    [issue] = issues_of(client, vet, cow["id"], "duplicate_record")
    assert issue["severity"] == "warning"
    assert "Вакцинация против ящура" in issue["message"]

    kk = client.get(f"/api/animals/{cow['id']}/passport?lang=kk", headers=vet).json()
    assert any(i["message"].startswith("Жазба екі рет енгізілген") for i in kk["issues"])


# 6. Время с часовым поясом


def test_timestamps_have_timezone(client, login):
    headers = login("zootech")
    cow = find_animal(client, headers, 1002)
    client.patch(f"/api/animals/{cow['id']}", json={"name": "Ромашка-2"}, headers=headers)
    entries = client.get("/api/audit", params={"animal_id": cow["id"]}, headers=login("manager")).json()
    assert entries
    for entry in entries:
        stamp = dt.datetime.fromisoformat(entry["created_at"].replace("Z", "+00:00"))
        assert stamp.tzinfo is not None
    history = client.get(f"/api/animals/{cow['id']}/passport", headers=headers).json()["history"]
    assert all(dt.datetime.fromisoformat(h["created_at"].replace("Z", "+00:00")).tzinfo for h in history)
