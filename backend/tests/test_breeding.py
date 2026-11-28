import datetime as dt

import pytest

from app.services.breeding import inbreeding, is_beef_breed, sire_line

# ---------- Родословная и коэффициент инбридинга ----------

# 3 — тёлка: отец бык 20, мать 2; у 2 отец бык 10, мать 1; у 1 отец бык 30
PARENTS = {3: (2, 20), 2: (1, 10), 1: (None, 30)}


def test_sire_line_walks_dam_line():
    assert sire_line(3, PARENTS.get) == [(20, 1), (10, 2), (30, 3)]
    assert sire_line(3, PARENTS.get, depth=2) == [(20, 1), (10, 2)]
    assert sire_line(99, PARENTS.get) == []


def test_sire_line_survives_loop_in_bad_data():
    looped = {1: (2, 10), 2: (1, 20)}
    assert sire_line(1, looped.get) == [(10, 1), (20, 2)]


@pytest.mark.parametrize(
    ("bull", "f", "generation"),
    [(20, 0.25, 1), (10, 0.125, 2), (30, 0.0625, 3), (40, 0.0, None)],
)
def test_inbreeding_by_wright(bull, f, generation):
    assert inbreeding(sire_line(3, PARENTS.get), bull) == (f, generation)


def test_inbreeding_sums_repeated_ancestor():
    # Бык 10 — и отец, и дед по матери: 25% + 12,5%
    twice = {3: (2, 10), 2: (1, 10), 1: (None, None)}
    assert inbreeding(sire_line(3, twice.get), 10) == (0.375, 1)


def test_beef_breeds():
    assert is_beef_breed("Абердин-ангусская")
    assert is_beef_breed("Казахская белоголовая")
    assert not is_beef_breed("Голштинская")
    assert not is_beef_breed(None)


# ---------- API на демо-стаде ----------
# Бурёнка (1002): мать Зорька, отец Rinaldo; Ласточка (1003): мать Зорька, отец Maverick.


def _id(client, headers, inv: int) -> int:
    return client.get(f"/api/animals/lookup/{inv}", headers=headers).json()["id"]


def _bull_id(client, headers, code: str) -> int:
    return next(b["id"] for b in client.get("/api/bulls", headers=headers).json() if b["code"] == code)


def test_advice_forbids_father(client, login):
    headers = login("zootech")
    data = client.get(f"/api/breeding/animals/{_id(client, headers, 1003)}/bulls", headers=headers).json()
    by_code = {o["bull"]["code"]: o for o in data["options"]}

    maverick = by_code["200HO11873"]
    assert maverick["risk"] == "forbidden"
    assert maverick["allowed"] is False
    assert maverick["relation"] == "отец"
    assert maverick["inbreeding_pct"] == 25.0
    assert data["options"][-1]["bull"]["code"] == "200HO11873"  # запрещённые — в конце

    assert data["recommended"]["risk"] == "ok"
    assert data["recommended"]["bull"]["code"] != "200HO11873"
    assert [p["relation"] for p in data["pedigree_bulls"]] == ["отец"]
    assert "Нельзя" in data["message"]


def test_advice_forbids_only_relatives(client, login):
    # У Бурёнки отец — Rinaldo, но отец матери (Зорьки) в демо не записан
    headers = login("zootech")
    burenka = _id(client, headers, 1002)
    data = client.get(f"/api/breeding/animals/{burenka}/bulls", headers=headers).json()
    by_code = {o["bull"]["code"]: o for o in data["options"]}
    assert by_code["011HO14592"]["risk"] == "forbidden"
    assert all(o["risk"] == "ok" for code, o in by_code.items() if code != "011HO14592")


def test_advice_unknown_animal(client, login):
    assert client.get("/api/breeding/animals/99999/bulls", headers=login("vet")).status_code == 404


def test_insemination_by_father_is_blocked(client, login):
    headers = login("zootech")
    lastochka = _id(client, headers, 1003)
    maverick = _bull_id(client, headers, "200HO11873")
    today = dt.date.today().isoformat()
    payload = {"animal_id": lastochka, "date": today, "bull_id": maverick}

    blocked = client.post("/api/inseminations", json=payload, headers=headers)
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert detail["code"] == "related_bull"
    assert detail["inbreeding_pct"] == 25.0
    assert "отец" in detail["message"]

    confirmed = client.post("/api/inseminations", json={**payload, "allow_related": True}, headers=headers)
    assert confirmed.status_code == 201, confirmed.text
    assert "allow_related" not in confirmed.json()


def test_insemination_by_unrelated_bull_passes(client, login):
    headers = login("zootech")
    payload = {
        "animal_id": _id(client, headers, 1003),
        "date": dt.date.today().isoformat(),
        "bull_id": _bull_id(client, headers, "KZ-HO-0502"),
    }
    assert client.post("/api/inseminations", json=payload, headers=headers).status_code == 201


def test_breeding_plan(client, login):
    data = client.get("/api/breeding/plan", headers=login("zootech")).json()
    # Ромашка — яловая, Сауле — после отёла не осеменена. Бурёнка ещё в периоде ожидания (40 дн.)
    assert [i["animal"]["inv_number"] for i in data["items"]] == [1007, 1008]
    for item in data["items"]:
        assert item["category"] == "cow"
        assert item["category_label"] == "корова"
        assert item["recommended"] is not None
        assert item["recommended"]["code"] not in {b["code"] for b in item["alternatives"]}
    assert sum(data["load_by_bull"].values()) == 2


def test_inbreeding_history(client, login):
    data = client.get("/api/breeding/inbreeding", headers=login("manager")).json()
    # В демо Бурёнку когда-то осеменили её же отцом Rinaldo
    assert data["related_inseminations"] == 1
    assert data["related_by_relation"] == {"father": 1}
    assert data["related_pregnant_by_relation"] == {"father": 1}
    assert data["relation_labels"] == {"father": "отец"}
    assert data["insights"] and "собственным отцом" in data["insights"][0]["text"]


def test_inbred_calf_is_reported(client, login):
    headers = login("operator")
    burenka = _id(client, headers, 1002)
    calving = {
        "animal_id": burenka,
        "date": dt.date.today().isoformat(),
        "calf_sex": "female",
        "calf_inv_number": 1450,
    }
    # Отцом телёнка станет бык последнего осеменения — Rinaldo, отец самой Бурёнки
    assert client.post("/api/calvings", json=calving, headers=headers).status_code == 201
    data = client.get("/api/breeding/inbreeding", headers=login("manager")).json()
    calf = next(i for i in data["items"] if i["animal"]["inv_number"] == 1450)
    assert calf["inbreeding_pct"] == 25.0
    assert calf["note"] == "отец — он же отец матери"
    assert data["inbred_in_herd"] == 1


def test_overview_includes_inbreeding(client, login):
    data = client.get("/api/analytics/overview", headers=login("manager")).json()
    assert any(i["code"] == "inbreeding" for i in data["insights"])
