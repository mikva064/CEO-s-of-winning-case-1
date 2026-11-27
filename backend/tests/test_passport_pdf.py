import datetime as dt
import io
import re

import pytest
from reportlab.graphics.barcode.qr import QrCodeWidget  # noqa: F401  (проверка, что QR доступен)

from app.services import passport_token


def _animal_id(client, headers, inv: int) -> int:
    return client.get(f"/api/animals/lookup/{inv}", headers=headers).json()["id"]


def _download(client, headers, animal_id: int):
    response = client.get(f"/api/animals/{animal_id}/passport.pdf", headers=headers)
    assert response.status_code == 200, response.text
    return response


def _token_from_audit(client, login, animal_id: int) -> str:
    entries = client.get("/api/audit", params={"animal_id": animal_id}, headers=login("manager")).json()
    export = next(e for e in entries if e["entity"] == "passport_pdf")
    return export["changes"]["token"]


# ---------- Токен ----------


def test_token_roundtrip_and_tamper():
    issued = dt.datetime(2026, 11, 1, 10, 0, tzinfo=dt.UTC)
    token = passport_token.issue(42, "0123456789ab", issued)
    parsed = passport_token.read(token)
    assert parsed is not None
    assert (parsed.animal_id, parsed.digest, parsed.issued_at) == (42, "0123456789ab", issued)

    # Подмена номера животного или отпечатка ломает подпись
    assert passport_token.read(token.replace("42.", "43.", 1)) is None
    assert passport_token.read(token.replace("0123456789ab", "0123456789ac")) is None
    assert passport_token.read("мусор") is None


def test_token_found_in_qr_url():
    token = passport_token.issue(7, "aaaaaaaaaaaa")
    url = passport_token.verify_url(token)
    assert len(url) < 120  # короткий QR легче читается с бумаги
    assert passport_token.find_in_text(url).animal_id == 7
    assert passport_token.find_in_text(f"  {url}?utm=1 ").animal_id == 7
    assert passport_token.find_in_text("KZT146509510") is None


# ---------- PDF ----------


def test_passport_pdf(client, login):
    headers = login("vet")
    zorka = _animal_id(client, headers, 1001)
    response = _download(client, headers, zorka)
    assert response.headers["content-type"] == "application/pdf"
    assert "passport_KZT146509510.pdf" in response.headers["content-disposition"]
    pdf = response.content
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 5000
    # Шрифт встроен в документ (иначе кириллица не отобразится)
    assert b"FontFile2" in pdf


def test_pdf_for_animal_without_inzh_and_disposed(client, login):
    headers = login("manager")
    for inv in (1004, 1005):  # бычок без ИНЖ и отца; выбракованная корова
        response = _download(client, headers, _animal_id(client, headers, inv))
        assert response.content.startswith(b"%PDF")


def test_pdf_text_contains_passport_data(client, login):
    pypdf = pytest.importorskip("pypdf")
    headers = login("zootech")
    burenka = _animal_id(client, headers, 1002)
    pdf = _download(client, headers, burenka).content
    text = " ".join(page.extract_text() for page in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    text = re.sub(r"\s+", " ", text)
    for expected in ("Паспорт животного", "KZT167533120", "Бурёнка", "Зорька", "Мастит клинический", "НЕ СДАВАТЬ"):
        assert expected in text


def test_pdf_export_is_audited(client, login):
    headers = login("operator")
    zorka = _animal_id(client, headers, 1001)
    _download(client, headers, zorka)
    entries = client.get("/api/audit", params={"animal_id": zorka}, headers=login("manager")).json()
    export = next(e for e in entries if e["entity"] == "passport_pdf")
    assert export["action"] == "export"
    assert export["user_role"] == "operator"


def test_pdf_unknown_animal(client, login):
    assert client.get("/api/animals/99999/passport.pdf", headers=login("vet")).status_code == 404


def test_pdf_requires_login(client):
    assert client.get("/api/animals/1/passport.pdf").status_code == 401


# ---------- Проверка по QR ----------


def test_verify_fresh_passport(client, login):
    headers = login("vet")
    zorka = _animal_id(client, headers, 1001)
    _download(client, headers, zorka)
    token = _token_from_audit(client, login, zorka)

    check = client.get(f"/api/public/passport/{token}").json()  # без входа
    assert check["valid"] is True
    assert check["data_changed"] is False
    assert check["inzh"] == "KZT146509510"
    assert check["status"] == "in_herd"
    # Наружу не уходит история лечения и осеменений
    assert "treatments" not in check and "inseminations" not in check

    page = client.get(f"/verify/{token}")
    assert page.status_code == 200
    assert "Документ подлинный и актуален" in page.text
    assert "KZT146509510" in page.text


def test_verify_detects_changes_after_print(client, login):
    headers = login("vet")
    zorka = _animal_id(client, headers, 1001)
    _download(client, headers, zorka)
    token = _token_from_audit(client, login, zorka)

    treatment = {"animal_id": zorka, "date": dt.date.today().isoformat(), "diagnosis": "Пододерматит"}
    assert client.post("/api/treatments", json=treatment, headers=headers).status_code == 201

    check = client.get(f"/api/public/passport/{token}").json()
    assert check["valid"] is True
    assert check["data_changed"] is True
    assert "вносились записи" in client.get(f"/verify/{token}").text


def test_verify_rejects_forged_token(client):
    forged = passport_token.issue(1, "000000000000")[:-3] + "AAA"
    assert client.get(f"/api/public/passport/{forged}").json()["valid"] is False
    page = client.get(f"/verify/{forged}")
    assert page.status_code == 404
    assert "не прошёл проверку" in page.text


def test_scan_understands_passport_qr(client, login):
    headers = login("operator")
    zorka = _animal_id(client, headers, 1001)
    _download(client, headers, zorka)
    url = passport_token.verify_url(_token_from_audit(client, login, zorka))

    result = client.get("/api/animals/scan", params={"text": url}, headers=headers).json()
    assert len(result["candidates"]) == 1
    candidate = result["candidates"][0]
    assert candidate["match"] == "passport_qr"
    assert candidate["confidence"] == 1.0
    assert candidate["card"]["animal"]["inv_number"] == 1001
