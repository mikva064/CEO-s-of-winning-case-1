import io
import re
import string

import pytest

from app import i18n
from app.i18n.messages import MESSAGES, UNITS

KK = {"Accept-Language": "kk-KZ,kk;q=0.9,ru;q=0.8"}


# ---------- Словарь ----------


def _params(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


@pytest.mark.parametrize("key", sorted(MESSAGES))
def test_every_key_has_both_languages_with_same_params(key):
    ru, kk = MESSAGES[key]
    assert ru.strip() and kk.strip(), key
    assert _params(ru) == _params(kk), key


def test_kazakh_text_is_not_a_copy_of_russian():
    # Совпадать могут только термины и подписи вида «Диагноз», «Препарат», «мастит»
    same = [key for key, (ru, kk) in MESSAGES.items() if ru == kk]
    assert len(same) < 15, same


# ---------- Выбор языка ----------


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("kk-KZ,kk;q=0.9,ru;q=0.8", "kk"),
        ("ru-RU,ru;q=0.9,en;q=0.8", "ru"),
        ("en-US,kk;q=0.5", "kk"),
        ("en-US,en;q=0.9", None),
        ("kz", "kk"),
        ("ru;q=0.5,kk;q=0.9", "kk"),
        ("", None),
        (None, None),
    ],
)
def test_parse_accept_language(header, expected):
    assert i18n.parse_accept_language(header) == expected


def test_query_param_wins_over_header():
    assert i18n.resolve("kk", "ru-RU") == "kk"
    assert i18n.resolve("ru", "kk-KZ") == "ru"
    assert i18n.resolve("xx", "kk-KZ") == "kk"
    assert i18n.resolve(None, None) == "ru"


def test_count_in_both_languages():
    token = i18n.set_lang("ru")
    try:
        assert [i18n.count(n, "day") for n in (1, 3, 5, 21)] == ["1 день", "3 дня", "5 дней", "21 день"]
        assert i18n.times(4) == "в 4 раза"
    finally:
        i18n.reset(token)
    token = i18n.set_lang("kk")
    try:
        # В казахском существительное после числа не меняется
        assert [i18n.count(n, "day") for n in (1, 3, 5)] == ["1 күн", "3 күн", "5 күн"]
        assert i18n.times(4) == "4 есе"
        assert i18n.t("err.not_found.animal") == "Жануар табылмады"
    finally:
        i18n.reset(token)


# ---------- API на казахском ----------


def test_errors_in_kazakh(client):
    response = client.post("/api/auth/token", data={"username": "zootech", "password": "wrong"}, headers=KK)
    assert response.status_code == 401
    assert response.json()["detail"] == "Логин немесе құпиясөз қате"
    assert response.headers["content-language"] == "kk"

    anonymous = client.get("/api/animals?lang=kk")
    assert anonymous.status_code == 401
    assert anonymous.json()["detail"] == "Жүйеге кіру қажет"


def test_default_is_russian(client):
    response = client.get("/api/animals")
    assert response.json()["detail"] == "Требуется вход в систему"
    assert response.headers["content-language"] == "ru"


def test_analytics_in_kazakh(client, login):
    headers = {**login("manager"), **KK}
    data = client.get("/api/analytics/overview", headers=headers).json()
    texts = " ".join(i["text"] for i in data["insights"])
    assert "сиыр" in texts
    assert "коров" not in texts

    report = client.get("/api/analytics/reproduction", headers=headers).json()
    titles = {b["key"]: b["title"] for b in report["breakdowns"]}
    assert titles["category"] == "Қашарлар мен сиырлар"
    intervals = {i["key"]: i["label"] for i in report["overall"]["return_intervals"]}
    assert intervals["missed"] == "36–48 күн (бір күйлеу өткізіп алынған)"
    # Имена техников — данные хозяйства, их не переводим
    technicians = next(b for b in report["breakdowns"] if b["key"] == "technician")
    assert "Ахметов Б." in {r["value"] for r in technicians["rows"]}


def test_breeding_in_kazakh(client, login):
    headers = {**login("zootech"), **KK}
    plan = client.get("/api/breeding/plan", headers=headers).json()
    assert {i["category_label"] for i in plan["items"]} == {"сиыр"}

    lastochka = client.get("/api/animals/lookup/1003", headers=headers).json()["id"]
    advice = client.get(f"/api/breeding/animals/{lastochka}/bulls", headers=headers).json()
    forbidden = next(o for o in advice["options"] if o["risk"] == "forbidden")
    assert forbidden["relation"] == "атасы"
    assert advice["message"].startswith("Болмайды:")


def test_related_bull_error_in_kazakh(client, login):
    headers = {**login("zootech"), **KK}
    lastochka = client.get("/api/animals/lookup/1003", headers=headers).json()["id"]
    maverick = next(b["id"] for b in client.get("/api/bulls", headers=headers).json() if b["code"] == "200HO11873")
    response = client.post(
        "/api/inseminations",
        json={"animal_id": lastochka, "date": "2025-01-10", "bull_id": maverick},
        headers=headers,
    )
    assert response.status_code == 409
    assert "сиырдың атасы" in response.json()["detail"]["message"]


def test_passport_issues_and_timeline_in_kazakh(client, login):
    headers = {**login("vet"), **KK}
    bull_calf = client.get("/api/animals/lookup/1004", headers=headers).json()["id"]
    passport = client.get(f"/api/animals/{bull_calf}/passport", headers=headers).json()
    assert "ИНЖ жоқ" in {i["message"] for i in passport["issues"]}
    assert passport["timeline"][0]["title"] == "Туылуы"


def test_pdf_and_verify_page_in_kazakh(client, login):
    pypdf = pytest.importorskip("pypdf")
    headers = {**login("vet"), **KK}
    zorka = client.get("/api/animals/lookup/1001", headers=headers).json()["id"]
    pdf = client.get(f"/api/animals/{zorka}/passport.pdf", headers=headers).content
    text = re.sub(r"\s+", " ", " ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages))
    assert "Жануар паспорты" in text
    assert "Шығу тегі" in text

    entries = client.get("/api/audit", params={"animal_id": zorka}, headers=login("manager")).json()
    token = next(e for e in entries if e["entity"] == "passport_pdf")["changes"]["token"]
    page = client.get(f"/verify/{token}", headers=KK)
    assert "Құжат түпнұсқа және өзекті" in page.text
    assert '<html lang="kk">' in page.text
    assert "Документ подлинный" in client.get(f"/verify/{token}?lang=ru").text


def test_units_have_all_forms():
    for unit, (ru_forms, kk_word) in UNITS.items():
        assert len(ru_forms) == 3 and all(ru_forms), unit
        assert kk_word, unit
