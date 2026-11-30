"""Правки по итогам проверки «как жюри»: права на чтение, закреплённая дата, родство в паспорте, кэш."""

import datetime as dt

from app import cache
from app.config import settings

TODAY = dt.date.today()


def _id(client, headers, inv: int) -> int:
    r = client.get(f"/api/animals/lookup/{inv}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _bull_id(client, headers, code: str) -> int:
    return next(b["id"] for b in client.get("/api/bulls", headers=headers).json() if b["code"] == code)


# ---------- права на чтение ----------


def test_operator_does_not_see_inseminations_and_vet_events(client, login):
    headers = login("operator")
    data = client.get(f"/api/animals/{_id(client, headers, 1001)}/passport", headers=headers).json()
    assert data["inseminations"] == [] and data["vet_events"] == []
    assert set(data["hidden_sections"]) == {"inseminations", "vet_events"}
    kinds = {i["kind"] for i in data["timeline"]}
    assert not kinds & {"insemination", "ultrasound", "vet_event"}
    assert {"calving", "movement"} <= kinds  # своя работа видна
    assert data["lactations"]  # удои — работа оператора


def test_vet_and_manager_see_everything(client, login):
    for role in ("vet", "manager"):
        headers = login(role)
        data = client.get(f"/api/animals/{_id(client, headers, 1001)}/passport", headers=headers).json()
        assert data["hidden_sections"] == []
        assert data["inseminations"]


def test_hidden_journal_list_is_forbidden(client, login):
    assert client.get("/api/inseminations", headers=login("operator")).status_code == 403
    assert client.get("/api/vet-events", headers=login("zootech")).status_code == 403
    assert client.get("/api/inseminations", headers=login("zootech")).status_code == 200
    assert client.get("/api/milk-tests", headers=login("operator")).status_code == 200


# ---------- закреплённая дата отчётов ----------


def test_event_after_fixed_as_of_is_rejected(client, login):
    headers = login("operator")
    cow = _id(client, headers, 1001)
    fixed = TODAY - dt.timedelta(days=10)
    old, settings.as_of_date = settings.as_of_date, fixed
    try:
        meta = client.get("/api/meta").json()
        assert meta == {"as_of": fixed.isoformat(), "as_of_fixed": True}
        late = client.post("/api/milk-tests", json={"animal_id": cow, "date": TODAY.isoformat(), "milk_kg": 30}, headers=headers)
        assert late.status_code == 422
        assert fixed.strftime("%d.%m.%Y") in late.json()["detail"]
        ok = client.post("/api/milk-tests", json={"animal_id": cow, "date": fixed.isoformat(), "milk_kg": 30}, headers=headers)
        assert ok.status_code == 201, ok.text
    finally:
        settings.as_of_date = old
    assert client.get("/api/meta").json()["as_of_fixed"] is False


# ---------- родство в паспорте ----------


def test_related_insemination_shows_in_passport(client, login):
    headers = login("zootech")
    lastochka = _id(client, headers, 1003)
    maverick = _bull_id(client, headers, "200HO11873")  # её отец
    r = client.post(
        "/api/inseminations",
        json={"animal_id": lastochka, "date": TODAY.isoformat(), "bull_id": maverick, "allow_related": True},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    issues = client.get(f"/api/animals/{lastochka}/passport", headers=headers).json()["issues"]
    related = [i for i in issues if i["code"] == "related_insemination"]
    assert related and "25.0%" in related[0]["message"]

    summary = client.get("/api/herd/summary", headers=headers).json()
    assert summary["issues_by_code"].get("related_insemination", 0) >= 1
    page = client.get("/api/herd/incomplete?code=related_insemination", headers=headers).json()
    assert lastochka in {i["animal"]["id"] for i in page["items"]}


# ---------- кэш отчётов ----------


def test_herd_cache_refreshes_after_write(client, login):
    headers = login("vet")
    before = client.get("/api/herd/milk-withdrawal", headers=headers).json()
    assert client.get("/api/herd/milk-withdrawal", headers=headers).json() == before  # из кэша
    cow = _id(client, headers, 1001)
    r = client.post(
        "/api/treatments",
        json={"animal_id": cow, "date": TODAY.isoformat(), "diagnosis": "Мастит", "drug": "Мастиет форте",
              "course_days": 4, "milk_withdrawal_days": 5},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    after = client.get("/api/herd/milk-withdrawal", headers=headers).json()
    assert cow in {i["animal"]["id"] for i in after}


def test_cache_key_includes_language(client, login):
    headers = login("manager")
    ru = client.get("/api/analytics/overview", headers=headers).json()
    kk = client.get("/api/analytics/overview?lang=kk", headers=headers).json()
    if ru["insights"]:
        assert ru["insights"][0]["text"] != kk["insights"][0]["text"]
    assert cache._store  # отчёты запомнены
