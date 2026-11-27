"""Сканирование бирки: распознанный текст с ошибками → нужное животное."""

import pytest

from app.services.scan import _within_one_edit, digit_runs


def scan(client, headers, text: str) -> dict:
    response = client.get("/api/animals/scan", params={"text": text}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def first(result: dict) -> tuple[int, str, float]:
    c = result["candidates"][0]
    return c["card"]["animal"]["inv_number"], c["match"], c["confidence"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("KZT146509510", ["146509510"]),
        ("KZT14650951O", ["146509510"]),  # O вместо 0
        ("K2T 1465 0951 0", ["146509510"]),  # номер разбит на куски, Z→2 в префиксе
        ("KZT 146509510 / 2024", ["146509510", "2024"]),  # год с бирки не слипается с ИНЖ
        ("kzt146S09Sl0", ["146509510"]),  # S→5, l→1
    ],
)
def test_digit_runs(text, expected):
    runs, _ = digit_runs(text)
    assert set(expected) <= set(runs)
    assert all(len(r) <= 10 for r in runs)


def test_within_one_edit():
    assert _within_one_edit("146509510", "146509519")  # замена
    assert _within_one_edit("146509510", "14650951")  # потеряна цифра
    assert _within_one_edit("146509510", "1465095100")  # лишняя цифра
    assert not _within_one_edit("146509510", "146509599")


@pytest.mark.parametrize(
    ("text", "inv", "match", "min_confidence"),
    [
        ("KZT146509510", 1001, "inzh_exact", 1.0),
        ("KZT14650951O", 1001, "inzh_exact", 0.9),
        ("kzt 1465 0951 0", 1001, "inzh_exact", 0.9),
        ("509510", 1001, "inzh_suffix", 0.5),  # на бирке крупно — последние цифры
        ("KZT146509519", 1001, "inzh_fuzzy", 0.5),  # одна цифра прочитана неверно
        ("KZT14650951", 1001, "inzh_fuzzy", 0.5),  # одна цифра потерялась
        ("1002", 1002, "inv_number", 0.9),  # номер на ошейнике
    ],
)
def test_scan_finds_animal(client, login, text, inv, match, min_confidence):
    result = scan(client, login("operator"), text)
    found_inv, found_match, confidence = first(result)
    assert (found_inv, found_match) == (inv, match)
    assert confidence >= min_confidence


def test_scan_card_shows_what_matters_in_barn(client, login):
    card = scan(client, login("operator"), "KZT167533120")["candidates"][0]["card"]
    assert card["animal"]["name"] == "Бурёнка"
    assert card["milk_withdrawal_until"] is not None  # на лечении — молоко не сдавать
    assert 0 < len(card["last_events"]) <= 3


def test_scan_prefers_animal_in_herd_when_number_reused(client, login):
    zootech = login("zootech")
    # Инв. № 1005 был у выбракованной коровы, теперь его носит новая тёлка
    created = client.post(
        "/api/animals", json={"inv_number": 1005, "sex": "female", "name": "Новенькая"}, headers=zootech
    )
    assert created.status_code == 201, created.text

    result = scan(client, zootech, "1005")
    names = [c["card"]["animal"]["name"] for c in result["candidates"]]
    assert names == ["Новенькая", "Wilma"]


def test_scan_garbage_returns_nothing(client, login):
    assert scan(client, login("operator"), "абв ???")["candidates"] == []


def test_scan_route_not_confused_with_animal_id(client, login):
    assert client.get("/api/animals/scan", headers=login("operator")).status_code == 422  # нет text
