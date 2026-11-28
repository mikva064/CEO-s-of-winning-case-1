import datetime as dt

import pytest

from app.models import UltrasoundResult
from app.services import analytics
from app.i18n import count
from app.services.analytics import _rate_row, _Service, disease_group, wilson


def _service(result, **fields) -> _Service:
    defaults = dict(
        animal_id=1,
        date=dt.date(2026, 1, 10),
        result=result,
        technician="Т",
        detection_method="наблюдение",
        sexed=False,
        bull="B",
        cycle_start=None,
        number_in_cycle=1,
        parity=1,
        disease=analytics.NO_DISEASE,
    )
    defaults.update(fields)
    return _Service(**defaults)


# ---------- Расчёты ----------


def test_wilson_interval_contains_rate_and_narrows_with_n():
    low, high = wilson(40, 100)
    assert low < 0.4 < high
    low_big, high_big = wilson(400, 1000)
    assert high_big - low_big < high - low


def test_rate_row_flags_only_significant_differences():
    pregnant, open_ = UltrasoundResult.pregnant, UltrasoundResult.open
    bad = [_service(pregnant)] * 20 + [_service(open_)] * 80  # 20% при средней 40%
    assert _rate_row("bad", "плохой бык", bad, overall=0.4).flag == "below"

    noisy = [_service(pregnant)] * 3 + [_service(open_)] * 7  # мало данных — без выводов
    assert _rate_row("few", "мало данных", noisy, overall=0.4).flag is None

    same = [_service(pregnant)] * 39 + [_service(open_)] * 61
    row = _rate_row("same", "как все", same, overall=0.4)
    assert row.flag is None
    assert row.rate_pct == 39.0
    assert row.checked == 100


def test_rate_row_ignores_unchecked():
    row = _rate_row("x", "x", [_service(None), _service(UltrasoundResult.pregnant)], overall=0.4)
    assert row.inseminations == 2
    assert row.checked == 1
    assert row.rate_pct == 100.0


@pytest.mark.parametrize(
    ("diagnosis", "group"),
    [
        ("Задержание последа", analytics.UTERINE),
        ("эндометрит острый", analytics.UTERINE),
        ("кетоз субклин.", analytics.METABOLIC),
        ("Мастит (з/л четв.)", analytics.MASTITIS),
        ("Болезнь Мортелларо", analytics.HOOVES),
        ("Пододерматит", analytics.HOOVES),
        ("Бронхопневмония", analytics.OTHER_DISEASE),
    ],
)
def test_disease_group(diagnosis, group):
    assert disease_group(diagnosis) == group


@pytest.mark.parametrize(
    ("n", "text"),
    [(1, "1 день"), (3, "3 дня"), (11, "11 дней"), (21, "21 день"), (24, "24 дня"), (373, "373 дня"), (115, "115 дней")],
)
def test_plural(n, text):
    assert count(n, "day") == text


# ---------- API на демо-стаде ----------


def test_reproduction_report(client, login):
    response = client.get("/api/analytics/reproduction", headers=login("manager"))
    assert response.status_code == 200, response.text
    data = response.json()
    overall = data["overall"]
    assert overall["inseminations"] == 9
    assert overall["checked"] == 8  # у Ласточки ещё нет УЗИ
    assert overall["pregnant"] == 4
    assert overall["inseminations_per_pregnancy"] == 2.0
    # Ромашка: 199 → 160 дней назад — пропущена охота
    intervals = {i["key"]: i["count"] for i in overall["return_intervals"]}
    assert intervals["missed"] == 1

    keys = [b["key"] for b in data["breakdowns"]]
    assert keys == list(analytics.BREAKDOWN_KEYS)
    by_disease = next(b for b in data["breakdowns"] if b["key"] == "recent_disease")
    uterine = next(r for r in by_disease["rows"] if r["key"] == analytics.UTERINE)
    assert uterine["checked"] == 1  # первое осеменение Ромашки — через 60 дней после эндометрита
    technicians = next(b for b in data["breakdowns"] if b["key"] == "technician")
    assert {r["value"] for r in technicians["rows"]} == {"Ахметов Б.", "Сейткали Н."}


def test_reproduction_period_filter(client, login):
    today = dt.date.today()
    data = client.get(
        "/api/analytics/reproduction",
        params={"date_from": (today - dt.timedelta(days=150)).isoformat()},
        headers=login("zootech"),
    ).json()
    # Последнее осеменение Ромашки (138 дн. назад), Зорьки (115) и Ласточки (35)
    assert data["overall"]["inseminations"] == 3


def test_repeat_breeders(client, login):
    data = client.get("/api/analytics/repeat-breeders", headers=login("vet")).json()
    assert data["total"] == 1
    item = data["items"][0]
    assert item["animal"]["inv_number"] == 1007
    assert item["failed_in_row"] == 4
    assert item["cull_candidate"] is True  # 280 дней без стельности
    assert "выбраковку" in item["recommendation"]
    assert item["diagnoses_since_calving"] == ["Эндометрит острый"]
    assert len(item["bulls"]) == 3

    stricter = client.get(
        "/api/analytics/repeat-breeders", params={"min_failures": 5}, headers=login("vet")
    ).json()
    assert stricter["total"] == 0


def test_mastitis_risk(client, login):
    data = client.get("/api/analytics/mastitis-risk", headers=login("vet")).json()
    assert [i["animal"]["inv_number"] for i in data["items"]] == [1008]
    item = data["items"][0]
    assert item["level"] == "high"
    assert item["scc_thousand"] == 520
    assert item["prev_scc_thousand"] == 280
    assert "удой упал" in item["reason"]
    assert data["high"] == 1 and data["medium"] == 0
    # Бурёнку уже лечат от мастита — в списке риска её нет, но случай учтён в статистике
    assert data["evidence"]["mastitis_cases"] == 1


def test_overview(client, login):
    response = client.get("/api/analytics/overview", headers=login("manager"))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["repeat_breeders"] == 1
    assert data["cull_candidates"] == 1
    assert data["mastitis_high"] == 1
    assert any(i["code"] == "repeat_breeders" for i in data["insights"])


def test_analytics_requires_login(client):
    assert client.get("/api/analytics/overview").status_code == 401
