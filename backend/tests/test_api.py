import datetime as dt

TODAY = dt.date.today()


def ago(days: int) -> str:
    return (TODAY - dt.timedelta(days=days)).isoformat()


def find_animal(client, headers, inv_number: int) -> dict:
    response = client.get(f"/api/animals/lookup/{inv_number}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def group_id(client, headers, name: str) -> int:
    groups = client.get("/api/groups", headers=headers).json()
    return next(g["id"] for g in groups if g["name"] == name)


# ---------- Вход и роли ----------


def test_login_rejects_wrong_password(client):
    response = client.post("/api/auth/token", data={"username": "vet", "password": "wrong"})
    assert response.status_code == 401


def test_requires_token(client):
    assert client.get("/api/animals").status_code == 401


def test_roles_limit_who_writes_what(client, login):
    cow = find_animal(client, login("zootech"), 1002)
    insemination = {"animal_id": cow["id"], "date": ago(1)}

    # Ветврач не вносит осеменения, оператор — лечение, руководитель — ничего
    assert client.post("/api/inseminations", json=insemination, headers=login("vet")).status_code == 403
    treatment = {"animal_id": cow["id"], "date": ago(1), "diagnosis": "Эндометрит"}
    assert client.post("/api/treatments", json=treatment, headers=login("operator")).status_code == 403
    assert client.post("/api/treatments", json=treatment, headers=login("manager")).status_code == 403

    assert client.post("/api/treatments", json=treatment, headers=login("vet")).status_code == 201
    assert client.post("/api/inseminations", json=insemination, headers=login("zootech")).status_code == 201


def test_audit_visible_to_manager_only(client, login):
    assert client.get("/api/audit", headers=login("operator")).status_code == 403
    response = client.get("/api/audit", headers=login("manager"))
    assert response.status_code == 200
    assert len(response.json()) > 0


# ---------- Реестр ----------


def test_search_and_lookup(client, login):
    headers = login("operator")
    page = client.get("/api/animals", params={"q": "Зорька"}, headers=headers).json()
    assert page["total"] == 1
    assert page["items"][0]["inv_number"] == 1001

    by_inzh = client.get("/api/animals/lookup/kzt146509510", headers=headers)
    assert by_inzh.json()["inv_number"] == 1001


def test_duplicate_inv_number_rejected(client, login):
    response = client.post(
        "/api/animals",
        json={"inv_number": 1001, "sex": "female"},
        headers=login("zootech"),
    )
    assert response.status_code == 409


def test_patch_records_who_changed_what(client, login):
    cow = find_animal(client, login("zootech"), 1003)
    response = client.patch(
        f"/api/animals/{cow['id']}", json={"name": "Ласточка-2"}, headers=login("zootech")
    )
    assert response.status_code == 200

    history = client.get(
        "/api/audit", params={"animal_id": cow["id"], "entity": "animals"}, headers=login("manager")
    ).json()
    latest = history[0]
    assert latest["action"] == "update"
    assert latest["user_name"] == "Ахметов Б."
    assert latest["changes"] == {"name": ["Ласточка", "Ласточка-2"]}


# ---------- Журналы событий ----------


def test_event_date_rules(client, login):
    headers = login("operator")
    cow = find_animal(client, headers, 1001)
    future = {"animal_id": cow["id"], "date": (TODAY + dt.timedelta(days=1)).isoformat(), "milk_kg": 20}
    assert client.post("/api/milk-tests", json=future, headers=headers).status_code == 422

    bull_calf = find_animal(client, headers, 1004)
    test_for_bull = {"animal_id": bull_calf["id"], "date": ago(1), "milk_kg": 20}
    assert client.post("/api/milk-tests", json=test_for_bull, headers=headers).status_code == 422

    culled = find_animal(client, headers, 1005)
    after_disposal = {"animal_id": culled["id"], "date": ago(1), "milk_kg": 20}
    response = client.post("/api/milk-tests", json=after_disposal, headers=headers)
    assert response.status_code == 422
    assert "выбыло" in response.json()["detail"]


def test_calving_registers_calf_with_parents(client, login):
    zootech = login("zootech")
    heifer = find_animal(client, zootech, 1003)
    bull = client.get("/api/bulls", params={"q": "KZ-HO-0502"}, headers=zootech).json()[0]

    response = client.post(
        "/api/calvings",
        json={
            "animal_id": heifer["id"],
            "date": ago(0),
            "ease": "лёгкий",
            "calf_sex": "female",
            "calf_weight_kg": 34,
            "calf_inv_number": 1400,
        },
        headers=login("operator"),
    )
    assert response.status_code == 201, response.text
    calving = response.json()
    assert calving["lactation_number"] == 1
    assert calving["calf"]["inv_number"] == 1400

    calf = client.get(f"/api/animals/{calving['calf_id']}", headers=zootech).json()
    assert calf["mother_id"] == heifer["id"]
    assert calf["father_id"] == bull["id"]
    assert calf["group"]["name"] == "Телята до 3 мес"


def test_movement_changes_current_group(client, login):
    headers = login("zootech")
    cow = find_animal(client, headers, 1006)
    dry = group_id(client, headers, "Сухостой")

    response = client.post(
        "/api/movements",
        json={"animal_id": cow["id"], "date": ago(0), "to_group_id": dry, "reason": "запуск"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["from_group"]["name"] == "Дойное стадо"
    assert find_animal(client, headers, 1006)["group"]["name"] == "Сухостой"


def test_disposal_sets_status_and_can_be_reverted(client, login):
    headers = login("zootech")
    cow = find_animal(client, headers, 1006)
    response = client.post(
        "/api/disposals",
        json={"animal_id": cow["id"], "date": ago(0), "kind": "sale", "act_number": "1/26"},
        headers=headers,
    )
    assert response.status_code == 201
    assert find_animal(client, headers, 1006)["status"] == "sold"

    second = client.post(
        "/api/disposals",
        json={"animal_id": cow["id"], "date": ago(0), "kind": "cull"},
        headers=headers,
    )
    assert second.status_code == 409

    assert client.delete(f"/api/disposals/{response.json()['id']}", headers=headers).status_code == 204
    assert find_animal(client, headers, 1006)["status"] == "in_herd"


# ---------- Паспорт ----------


def test_passport_collects_full_history(client, login):
    headers = login("vet")  # ветврач видит все журналы (оператору часть скрыта, см. test_review_fixes)
    cow = find_animal(client, headers, 1001)
    passport = client.get(f"/api/animals/{cow['id']}/passport", headers=headers)
    assert passport.status_code == 200, passport.text
    data = passport.json()

    assert data["animal"]["inzh"] == "KZT146509510"
    assert data["repro_state"] == "pregnant"
    assert data["expected_calving_date"] is not None
    assert {a["inv_number"] for a in data["offspring"]} == {1002, 1003, 1301}

    lactation = next(lac for lac in data["lactations"] if lac["number"] == 3)
    assert lactation["tests_count"] == 5
    assert lactation["yield_305_kg"] > 0

    kinds = {item["kind"] for item in data["timeline"]}
    assert {"birth", "arrival", "insemination", "ultrasound", "calving", "vet_event", "movement"} <= kinds
    assert any(i["code"] == "milk_test_gap" for i in data["issues"])
    assert len(data["history"]) > 0


def test_passport_flags_missing_data(client, login):
    headers = login("operator")
    bull_calf = find_animal(client, headers, 1004)
    codes = {
        i["code"]
        for i in client.get(f"/api/animals/{bull_calf['id']}/passport", headers=headers).json()["issues"]
    }
    assert {"no_inzh", "no_father"} <= codes


# ---------- Картина по стаду ----------


def test_herd_summary(client, login):
    data = client.get("/api/herd/summary", headers=login("manager")).json()
    assert data["total_in_herd"] == 8  # 9 голов, одна выбракована
    assert data["by_status"]["culled"] == 1
    assert data["repro"]["pregnant"] == 2
    assert data["under_milk_withdrawal"] == 1
    assert data["incomplete_animals"] >= 2
    assert sum(g["total"] for g in data["by_group"]) == data["total_in_herd"]


def test_incomplete_filter_by_code(client, login):
    data = client.get(
        "/api/herd/incomplete", params={"code": "no_inzh"}, headers=login("manager")
    ).json()
    assert [item["animal"]["inv_number"] for item in data["items"]] == [1004]


def test_milk_withdrawal_list(client, login):
    items = client.get("/api/herd/milk-withdrawal", headers=login("operator")).json()
    assert [i["animal"]["inv_number"] for i in items] == [1002]
    assert items[0]["days_left"] >= 0


def test_tasks(client, login):
    tasks = client.get("/api/herd/tasks", headers=login("zootech")).json()
    by_kind = {(t["kind"], t["animal"]["inv_number"]) for t in tasks}
    assert ("pregnancy_check", 1003) in by_kind
    assert ("dry_off", 1006) in by_kind
    assert ("expected_calving", 1006) in by_kind
