"""Сквозной импорт маленькой книги, в которую заложены все ловушки настоящего файла."""

import datetime as dt
import io

import openpyxl
import pytest
from sqlalchemy import select

from app.db import Base, SessionLocal, engine
from app.importer.loader import ImportConflict, run_import
from app.models import (
    Animal,
    AnimalStatus,
    Bull,
    Calving,
    Disposal,
    HerdGroup,
    Insemination,
    MilkTest,
    Movement,
    Treatment,
    VetEvent,
)
from app.seed import ensure_users

D = dt.datetime

SHEETS = {
    "Быки": [
        ("Код", "Кличка", "Порода", "Поставщик", "Страна"),
        ("KZ-HO-0502", "Қыран", "Голштинская", "Асыл Түлік", "Казахстан"),
        ("200HO11873", "Maverick", "Голштинская", "Semex", "Канада"),
    ],
    "Реестр": [
        ("Инв. №", "ИНЖ", "Кличка", "Пол", "Порода", "Дата рождения", "Мать", "Отец",
         "Происхождение", "Номер страны происхождения", "Дата поступления", "Группа", "Статус", "Примечание"),
        # Инв. № 1001 носили две коровы: сначала импортная (выбракована), потом своя тёлка
        (1001.0, "KZ T1 46509510", "Thea", "тёлка", "голшт.", "14.04.2018", None, None,
         "импорт, Германия", "DE 014 138777999", "13.03.2022", None, "выбракована"),
        (1001.0, "KZT200000001", "Новая", "тёлка", "голштинская", D(2025, 5, 10), 1002.0, "ҚЫРАН",
         "собственного воспроизводства", None, None, "дойн.1", "в стаде"),
        (1002.0, "KZT200000002", "Berta", "тёлка", "ч/п", D(2020, 1, 1), None, None,
         "покупка, Казахстан", None, "13/03/2022", "Дойная гр. 1", "в стаде"),
        (1003.0, "KZT200000003", "Berta", "тёлка", "Голштинская", D(2020, 2, 1), None, None,
         "покупка, Казахстан", None, D(2022, 3, 13), "Раздой", "в стаде"),
    ],
    "Осеменения": [
        ("Дата", "Инв. №", "Бык", "Семя с заданным полом", "Техник", "Как выявили готовность", "Дата УЗИ", "Результат УЗИ"),
        (D(2022, 5, 1), 1001.0, "Maverick 200HO11873", None, "Ахметов Б.", "наблюдение", None, None),
        ("01.08.2024", 1002.0, "Maverick", "да", "Ахметов Б.", "синхронизация", D(2024, 9, 1), "стельная"),
        (D(2024, 8, 20), 1003.0, "ҚЫРАН", None, "Иванова Т.", "наблюдение", D(2024, 9, 20), "стельная"),
    ],
    "Отёлы": [
        ("Дата отёла", "Инв. № коровы", "№ лактации", "Ход отёла", "Пол телёнка", "Вес телёнка, кг", "Инв. № телёнка", "Примечание"),
        (D(2025, 5, 10), 1002.0, 0.0, "лёгкий", "т", 35.0, 1001.0, None),
        ("01.06.25", 1003.0, 2.0, "с помощью", "б", None, 3001.0, None),
    ],
    "Контрольные дойки": [
        ("Animal ID", "Test date", "Milk (kg)", "Fat (%)", "Protein (%)", "SCC (x1000/ml)", "DIM"),
        (1002.0, "2025-06-10", "24,3", 3.8, 3.2, 120.0, 31.0),
        (1002.0, "2025-07-10", 99.9, 3.7, 3.1, 140.0, 61.0),
    ],
    "Ветжурнал": [
        ("Дата", "Животное", "Диагноз", "Препарат", "Доза", "Способ введения", "Курс, дн.", "Ожидание по молоку, дн.", "Ветврач"),
        (D(2025, 5, 12), "Berta", "Задержание последа", "Окситоцин", "40 ЕД", "в/м", 1.0, 0.0, "Жумабаев Е.К."),
        (D(2025, 8, 1), "Berta", "Хромота", "Флунекс + расчистка", "по схеме", "местно/в/м", 3.0, 0.0, "Жумабаев Е.К."),
        ("02.08.2025", "1003 Berta", "Мастит", "Мастиет форте", "1 шприц", "интрацистернально", 4.0, 5.0, "Нурланова Д."),
    ],
    "Ветмероприятия": [
        ("Дата", "ИНЖ", "Мероприятие", "Препарат / метод", "Серия", "Результат"),
        ("15.03.2022", "kzt200000002", "Туберкулинизация", "ППД-туберкулин", "21-22", "отр."),
        (D(2022, 3, 15), "KZT999999999", "Туберкулинизация", "ППД-туберкулин", "21-22", "отр."),
    ],
    "Перемещения": [
        ("Дата", "Инв. №", "Откуда", "Куда", "Основание"),
        (D(2025, 1, 1), 1002.0, "Дойная гр. 1", "Госпиталь", "лечение"),
        (D(2025, 1, 5), 1002.0, "Госпиталь", None, "после лечения"),
    ],
    "Выбытие": [
        ("Дата", "ИНЖ", "Инв. №", "Вид выбытия", "Причина", "Живой вес, кг", "Акт №"),
        ("20/06/2023", "T146509510", 1001.0, "вынужденная выбраковка", "мастит", 520.0, "12/23"),
        (D(2025, 7, 15), "KZT300000001", 3001.0, "продажа", "реализация бычков на откорм", 60.0, "40/25"),
    ],
}


def make_workbook() -> bytes:
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for title, rows in SHEETS.items():
        sheet = workbook.create_sheet(title)
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        ensure_users(session)
        yield session


def by_inzh(db, inzh: str) -> Animal:
    return db.scalars(select(Animal).where(Animal.inzh == inzh)).one()


def test_import_resolves_messy_data(db):
    report = run_import(db, make_workbook())
    assert report.errors == []

    old = by_inzh(db, "KZT146509510")  # ИНЖ из «KZ T1 46509510» и «T146509510»
    new = by_inzh(db, "KZT200000001")
    berta_1002 = by_inzh(db, "KZT200000002")
    berta_1003 = by_inzh(db, "KZT200000003")

    # Инв. № 1001 выдавался дважды — события разошлись по датам
    assert old.status == AnimalStatus.culled and old.breed == "Голштинская"
    assert db.scalars(select(Disposal).where(Disposal.animal_id == old.id)).one().act_number == "12/23"
    assert db.scalars(select(Insemination).where(Insemination.animal_id == old.id)).one().date == dt.date(2022, 5, 1)
    assert new.status == AnimalStatus.in_herd
    assert new.mother_id == berta_1002.id
    assert new.father_id == db.scalars(select(Bull.id).where(Bull.code == "KZ-HO-0502")).one()

    # Отёл с «№ лактации 0» пересчитан, телёнок 1001 связан с реестром
    calving = db.scalars(select(Calving).where(Calving.animal_id == berta_1002.id)).one()
    assert calving.lactation_number == 1
    assert calving.calf_id == new.id

    # Бычок 3001 есть только в отёлах и выбытии — восстановлен целиком
    calf = by_inzh(db, "KZT300000001")
    assert calf.inv_number == 3001 and calf.status == AnimalStatus.sold
    assert calf.mother_id == berta_1003.id
    assert calf.father_id == db.scalars(select(Bull.id).where(Bull.code == "KZ-HO-0502")).one()
    assert report.restored_animals == 1

    # Удой «99.9» не загружен, «24,3» стал числом
    milk = sorted(db.scalars(select(MilkTest.milk_kg).where(MilkTest.animal_id == berta_1002.id)).all(), key=str)
    assert milk == [24.3, None]
    assert report.problem_counts["Нереальный удой: значение не загружено"] == 1

    # Ветжурнал: «Berta» с задержанием последа — та, что отелилась за 2 дня до этого
    treatments = db.scalars(select(Treatment).order_by(Treatment.date)).all()
    assert [(t.animal_id, t.diagnosis) for t in treatments] == [
        (berta_1002.id, "Задержание последа"),
        (berta_1003.id, "Мастит"),
    ]
    assert report.problem_counts["Кличка неоднозначна — нужен номер"] == 1  # «Berta», хромота

    # Возврат из госпиталя без «Куда» — в группу, где была до лечения
    back = db.scalars(select(Movement).where(Movement.reason == "после лечения")).one()
    assert db.get(HerdGroup, back.to_group_id).name == "Дойное 1"

    # Ветмероприятие с неизвестным ИНЖ пропущено, результат приведён к норме
    vet = db.scalars(select(VetEvent)).all()
    assert [(v.animal_id, v.result) for v in vet] == [(berta_1002.id, "отрицательно")]
    assert report.stats("Ветмероприятия").skipped == 1


def test_dry_run_changes_nothing(db):
    report = run_import(db, make_workbook(), dry_run=True)
    assert report.stats("Реестр").imported == 4
    assert db.scalars(select(Animal)).first() is None


def test_import_only_into_empty_base(db):
    run_import(db, make_workbook())
    with pytest.raises(ImportConflict):
        run_import(db, make_workbook())


def test_import_api(client, login):
    # client засеян демо-данными → загрузка без замены отказывает; после очистки — загружает
    files = {"file": ("data.xlsx", make_workbook(), "application/octet-stream")}
    response = client.post("/api/import/excel", params={"dry_run": False}, files=files, headers=login("admin"))
    assert response.status_code == 409
    assert "replace=true" in response.json()["detail"]

    assert client.post("/api/import/excel", files=files, headers=login("zootech")).status_code == 403

    from app.importer.__main__ import clear_herd

    with SessionLocal() as session:
        clear_herd(session)
    dry = client.post("/api/import/excel", files=files, headers=login("admin"))
    assert dry.status_code == 200, dry.text
    assert dry.json()["dry_run"] is True
    assert dry.json()["sheets"]["Реестр"]["imported"] == 4

    real = client.post("/api/import/excel", params={"dry_run": False}, files=files, headers=login("admin"))
    assert real.status_code == 200, real.text
    last = client.get("/api/import/last", headers=login("admin")).json()
    assert last["restored_animals"] == 1
    assert client.get("/api/herd/summary", headers=login("manager")).json()["total_in_herd"] == 3


# ---------- Защита данных при замене ----------


def broken_workbook() -> bytes:
    """Нет колонки «Пол» в реестре — файл не подходит."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Реестр"
    sheet.append(("Инв. №", "ИНЖ", "Кличка"))
    sheet.append((5001, "KZT500000001", "Новая"))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def count_animals(db) -> int:
    return len(db.scalars(select(Animal)).all())


def test_broken_file_never_clears_existing_data(db):
    from app.importer.loader import ImportFailed

    run_import(db, make_workbook())
    before = count_animals(db)
    with pytest.raises(ImportFailed) as failed:
        run_import(db, broken_workbook(), replace=True)
    assert any("Пол" in e for e in failed.value.report.errors)
    db.expire_all()
    assert count_animals(db) == before


def test_replace_is_atomic_when_loading_fails(db, monkeypatch):
    from app.importer import loader

    run_import(db, make_workbook())
    before = count_animals(db)

    def boom(self):
        raise RuntimeError("сбой посреди загрузки")

    monkeypatch.setattr(loader.Importer, "run", boom)
    with pytest.raises(RuntimeError):
        run_import(db, make_workbook(), replace=True)
    db.expire_all()
    assert count_animals(db) == before


def test_replace_swaps_data(db):
    run_import(db, make_workbook())
    run_import(db, make_workbook(), replace=True)
    assert count_animals(db) == 5  # не задвоилось: старые записи заменены


def test_dry_run_on_filled_base_keeps_data(db):
    run_import(db, make_workbook())
    before = count_animals(db)
    report = run_import(db, make_workbook(), dry_run=True)
    assert report.stats("Реестр").imported == 4
    db.expire_all()
    assert count_animals(db) == before


def test_cli_reset_with_broken_file_keeps_data(db, monkeypatch, capsys):
    from pathlib import Path

    from app.importer.__main__ import main

    run_import(db, make_workbook())
    before = count_animals(db)
    path = Path(__file__).with_name("_broken_import.xlsx")
    path.write_bytes(broken_workbook())
    monkeypatch.setattr("sys.argv", ["importer", str(path), "--reset"])
    try:
        assert main() == 1
    finally:
        path.unlink(missing_ok=True)
    assert "Импорт не выполнен" in capsys.readouterr().err
    db.expire_all()
    assert count_animals(db) == before


def test_api_rejects_unusable_files(client, login):
    admin = login("admin")
    broken = {"file": ("broken.xlsx", broken_workbook(), "application/octet-stream")}
    response = client.post("/api/import/excel", files=broken, headers=admin)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "База не изменена" in detail["message"]
    assert "Лист «Реестр»: нет колонок Пол" in detail["errors"]

    kk = client.post("/api/import/excel?lang=kk", files=broken, headers=admin).json()["detail"]
    assert "База өзгертілмеді" in kk["message"]

    text = {"file": ("ne_excel.xlsx", "это не Excel".encode(), "application/octet-stream")}
    response = client.post("/api/import/excel?lang=kk", files=text, headers=admin)
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Excel файлын ашу мүмкін болмады")
    # демо-стадо на месте
    assert client.get("/api/herd/summary", headers=login("manager")).json()["total_in_herd"] > 0
