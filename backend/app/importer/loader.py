"""Загрузка 9 листов в единую модель.

Главная сложность — сопоставить запись с животным:
  * ИНЖ — постоянный номер, но пишется по-разному (пробелы, регистр, потерянное «KZ»);
  * инвентарный номер после выбытия выдаётся снова, поэтому запись по инв. №
    относится к тому, кто носил этот номер В ДАТУ СОБЫТИЯ;
  * в ветжурнале иногда только кличка — ищем среди живших в ту дату;
  * часть телят есть только в журнале отёлов и выбытия — восстанавливаем их.

Порядок: быки → реестр → отёлы (восстановление телят) → выбытие → осеменения →
родители → контрольные дойки, лечение, ветмероприятия, перемещения.
"""

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.importer import normalize as N
from app.importer.excel import SHEETS, Row, read_workbook
from app.importer.report import ImportReport
from app.i18n import t
from app.models import (
    DISPOSAL_STATUS,
    Animal,
    AnimalStatus,
    AuditLog,
    Bull,
    Calving,
    Disposal,
    HerdGroup,
    Insemination,
    MilkTest,
    Movement,
    Sex,
    Treatment,
    User,
    VetEvent,
)

MAX_MILK_KG = 70.0
CALF_BIRTH_TOLERANCE_DAYS = 3
HOSPITAL_GROUP = "Госпиталь"

# Диагнозы, которые бывают только в первые недели после отёла:
# по ним можно отличить корову среди тёзок
POSTPARTUM_DIAGNOSES = ("послед", "эндометрит", "парез", "гипокальциеми", "кетоз")
POSTPARTUM_DAYS = 45


class ImportFailed(RuntimeError):
    """Файл не подходит для импорта (нет «Реестра», нет обязательных колонок). База не тронута."""

    def __init__(self, report: ImportReport):
        super().__init__(t("import.failed"))
        self.report = report


class ImportConflict(RuntimeError):
    """В базе уже есть животные: импорт делается в пустую базу."""


@dataclass
class Holder:
    animal: Animal
    start: dt.date | None
    end: dt.date | None = None

    def contains(self, date: dt.date) -> bool:
        return (self.start is None or self.start <= date) and (self.end is None or date <= self.end)


class AnimalIndex:
    """Поиск животного по ИНЖ, по инв. № на дату и по кличке на дату."""

    def __init__(self) -> None:
        self.by_inv: dict[int, list[Holder]] = defaultdict(list)
        self.by_inzh: dict[str, Animal] = {}
        self.by_name: dict[str, list[Holder]] = defaultdict(list)
        self.holder: dict[int, Holder] = {}  # id(animal) → Holder

    def add(self, animal: Animal, start: dt.date | None) -> None:
        holder = Holder(animal, start)
        self.by_inv[animal.inv_number].append(holder)
        self.holder[id(animal)] = holder
        if animal.inzh:
            self.by_inzh[animal.inzh] = animal
        if animal.name:
            self.by_name[animal.name.casefold()].append(holder)

    def set_inzh(self, animal: Animal, inzh: str) -> None:
        animal.inzh = inzh
        self.by_inzh[inzh] = animal

    def set_end(self, animal: Animal, end: dt.date) -> None:
        self.holder[id(animal)].end = end

    def by_inv_on(self, inv: int, date: dt.date | None) -> Animal | None:
        holders = self.by_inv.get(inv, [])
        if not holders:
            return None
        if date is None:
            return holders[-1].animal if len(holders) == 1 else None
        containing = [h for h in holders if h.contains(date)]
        if containing:
            return max(containing, key=lambda h: h.start or dt.date.min).animal
        earlier = [h for h in holders if h.start is None or h.start <= date]
        return max(earlier, key=lambda h: h.start or dt.date.min).animal if earlier else None

    def by_name_on(self, name: str, date: dt.date) -> list[Animal]:
        return [h.animal for h in self.by_name.get(name.casefold(), []) if h.contains(date)]


class Importer:
    def __init__(self, db: Session, sheets: dict[str, list[Row]], report: ImportReport):
        self.db = db
        self.sheets = sheets
        self.report = report
        self.index = AnimalIndex()
        self.groups: dict[str, int] = {}
        self.bulls: N.BullResolver | None = None
        self.registry_status: dict[int, str] = {}  # id(animal) → статус из реестра
        self.raw_parents: dict[int, tuple] = {}  # id(animal) → (мать, отец, строка) как записано
        self.disposals: dict[int, dict] = {}  # id(animal) → данные акта выбытия
        self.restored: set[int] = set()
        self.calvings: list[tuple[Animal, dict, Animal | None]] = []
        self.inseminations: list[tuple[Animal, dict]] = []

    # ---------- общие помощники ----------

    def _title(self, key: str) -> str:
        return SHEETS[key].title

    def _date(self, row: Row, field: str, sheet: str, required: bool = True) -> dt.date | None:
        try:
            value, fixed = N.parse_date(row[field])
        except N.Unparsable as exc:
            self.report.problem("Не разобрана дата", self._title(sheet), row.number, str(exc))
            return None
        if fixed:
            self.report.fix("Даты в текстовом формате приведены к единому виду")
        if value is None and required:
            self.report.problem("Нет даты", self._title(sheet), row.number, "пустая дата")
        return value

    def _float(self, row: Row, field: str, sheet: str) -> float | None:
        try:
            value, fixed = N.parse_float(row[field])
        except N.Unparsable as exc:
            self.report.problem("Не разобрано число", self._title(sheet), row.number, str(exc))
            return None
        if fixed:
            self.report.fix("Числа с запятой/текстом приведены к числу")
        return value

    def _inzh(self, row: Row, sheet: str) -> str | None:
        try:
            value, fixed = N.normalize_inzh(row["inzh"])
        except N.Unparsable as exc:
            self.report.problem("ИНЖ не по формату", self._title(sheet), row.number, str(exc))
            return None
        if fixed:
            self.report.fix("ИНЖ исправлен (пробелы, регистр, потерянное «KZ»)")
        return value

    def _inv(self, row: Row, field: str = "inv") -> int | None:
        try:
            return N.parse_int(row[field])
        except N.Unparsable:
            return None

    def _group_id(self, raw) -> int | None:
        name, fixed = N.normalize_group(raw)
        if name is None:
            return None
        if fixed:
            self.report.fix("Названия групп сведены к единому справочнику")
        if name not in self.groups:
            group = HerdGroup(name=name)
            self.db.add(group)
            self.db.flush()
            self.groups[name] = group.id
        return self.groups[name]

    def _animal_by_inv(self, row: Row, date: dt.date | None, sheet: str, field: str = "inv") -> Animal | None:
        inv = self._inv(row, field)
        animal = self.index.by_inv_on(inv, date) if inv is not None else None
        if animal is None:
            self.report.skip(
                "Не найдено животное", self._title(sheet), row.number,
                f"инв. № {row[field]} на {date:%d.%m.%Y}" if date else f"инв. № {row[field]}",
            )
            return None
        if len(self.index.by_inv[inv]) > 1:
            self.report.fix("Инв. № выдавался повторно — запись отнесена к носителю номера на дату события")
        return animal

    # ---------- листы ----------

    def load_bulls(self) -> None:
        stats = self.report.stats(self._title("bulls"))
        for row in self.sheets["bulls"]:
            stats.rows += 1
            code = str(row["code"]).strip().upper() if not N.is_blank(row["code"]) else None
            if not code:
                self.report.skip("Бык без кода", self._title("bulls"), row.number, "пустой код")
                continue
            self.db.add(Bull(code=code, name=row["name"], breed=row["breed"],
                             supplier=row["supplier"], country=row["country"]))
            stats.imported += 1
        self.db.flush()
        bulls = self.db.execute(select(Bull.id, Bull.code, Bull.name)).all()
        self.bulls = N.BullResolver([tuple(b) for b in bulls])

    def load_registry(self) -> None:
        sheet = "registry"
        stats = self.report.stats(self._title(sheet))
        for row in self.sheets[sheet]:
            stats.rows += 1
            inv = self._inv(row)
            try:
                sex = N.normalize_sex(row["sex"])
                status = N.normalize_status(row["status"]) if not N.is_blank(row["status"]) else "in_herd"
            except N.Unparsable as exc:
                self.report.skip("Не разобрана строка реестра", self._title(sheet), row.number, str(exc))
                continue
            if inv is None:
                self.report.skip("Нет инв. №", self._title(sheet), row.number, "пустой инвентарный номер")
                continue

            inzh = self._inzh(row, sheet)
            if inzh and inzh in self.index.by_inzh:
                self.report.problem(
                    "Повтор ИНЖ в реестре", self._title(sheet), row.number,
                    f"{inzh} уже у инв. № {self.index.by_inzh[inzh].inv_number}; у этой записи ИНЖ снят",
                )
                inzh = None
            breed, breed_fixed = N.normalize_breed(row["breed"])
            if breed_fixed:
                self.report.fix("Породы сведены к единому написанию")
            birth = self._date(row, "birth", sheet, required=False)
            arrival = self._date(row, "arrival", sheet, required=False)
            notes = [str(row["note"]).strip()] if not N.is_blank(row["note"]) else []

            animal = Animal(
                inv_number=inv,
                inzh=inzh,
                name=str(row["name"]).strip() if not N.is_blank(row["name"]) else None,
                sex=sex,
                breed=breed,
                birth_date=birth,
                origin=N.normalize_origin(row["origin"]),
                origin_country_number=(str(row["origin_number"]).strip() or None)
                if not N.is_blank(row["origin_number"]) else None,
                arrival_date=arrival,
                group_id=self._group_id(row["group"]),
                status=AnimalStatus.disposed if status == "disposed" else AnimalStatus(status),
                note="; ".join(notes) or None,
            )
            self.raw_parents[id(animal)] = (row["mother"], row["father"], row.number)
            self.db.add(animal)
            self.index.add(animal, arrival or birth)
            self.registry_status[id(animal)] = status
            stats.imported += 1

    def load_calvings(self) -> None:
        sheet = "calvings"
        stats = self.report.stats(self._title(sheet))
        for row in self.sheets[sheet]:
            stats.rows += 1
            date = self._date(row, "date", sheet)
            if date is None:
                self.report.stats(self._title(sheet)).skipped += 1
                continue
            cow = self._animal_by_inv(row, date, sheet)
            if cow is None:
                continue
            if cow.sex != Sex.female:
                self.report.skip("Событие не подходит животному", self._title(sheet), row.number,
                                 f"отёл у бычка инв. № {cow.inv_number}")
                continue

            calf_sex = None
            if not N.is_blank(row["calf_sex"]):
                try:
                    calf_sex = N.normalize_sex(row["calf_sex"])
                    self.report.fix("Пол телёнка сведён к «тёлочка/бычок»")
                except N.Unparsable as exc:
                    self.report.problem("Не разобран пол телёнка", self._title(sheet), row.number, str(exc))
            lactation = self._inv(row, "lactation")
            if lactation is not None and lactation < 1:
                self.report.fix("Номер лактации 0 пересчитан по истории отёлов")
                lactation = None
            weight = self._float(row, "calf_weight", sheet)
            note = str(row["note"]).strip() if not N.is_blank(row["note"]) else None

            calf = self._calf_for(row, date, cow, calf_sex, note)
            data = {
                "date": date,
                "lactation_number": lactation,
                "ease": str(row["ease"]).strip() if not N.is_blank(row["ease"]) else None,
                "calf_sex": calf_sex,
                "calf_weight_kg": weight,
                "note": note,
            }
            self.calvings.append((cow, data, calf))
            stats.imported += 1

    def _calf_for(self, row: Row, date: dt.date, cow: Animal, sex: Sex | None, note: str | None) -> Animal | None:
        calf_inv = self._inv(row, "calf_inv")
        if calf_inv is None:
            return None
        calf = self.index.by_inv_on(calf_inv, date)
        if calf is not None and calf.birth_date and abs((calf.birth_date - date).days) <= CALF_BIRTH_TOLERANCE_DAYS:
            if calf.mother is None and self.raw_parents.get(id(calf), (None,))[0] is None:
                calf.mother = cow
                self.report.fix("Мать телёнка восстановлена по журналу отёлов")
            return calf
        if sex is None:
            self.report.problem("Телёнок не зарегистрирован", self._title("calvings"), row.number,
                                f"инв. № {calf_inv}: нет в реестре и не указан пол")
            return None

        died = note is not None and "не выжил" in note.lower()
        calf = Animal(
            inv_number=calf_inv,
            sex=sex,
            breed=cow.breed,
            birth_date=date,
            mother=cow,
            origin="собственное",
            status=AnimalStatus.dead if died else AnimalStatus.disposed,
            note="Восстановлен из журнала отёлов: в реестре отсутствовал",
        )
        self.db.add(calf)
        self.index.add(calf, date)
        self.restored.add(id(calf))
        self.report.restored_animals += 1
        return calf

    def load_disposals(self) -> None:
        sheet = "disposals"
        stats = self.report.stats(self._title(sheet))
        for row in self.sheets[sheet]:
            stats.rows += 1
            date = self._date(row, "date", sheet)
            try:
                kind = N.normalize_disposal_kind(row["kind"])
            except N.Unparsable as exc:
                self.report.skip("Не разобран вид выбытия", self._title(sheet), row.number, str(exc))
                continue
            if date is None:
                stats.skipped += 1
                continue

            inzh = self._inzh(row, sheet)
            inv = self._inv(row)
            animal = self.index.by_inzh.get(inzh) if inzh else None
            by_inv = self.index.by_inv_on(inv, date) if inv is not None else None
            if animal is not None and inv is not None and animal.inv_number != inv:
                self.report.problem("ИНЖ и инв. № указывают на разных животных", self._title(sheet), row.number,
                                    f"{inzh} — это инв. № {animal.inv_number}, а в акте {inv}; взят ИНЖ")
            if animal is None:
                animal = by_inv
                if animal is not None and inzh and animal.inzh is None:
                    self.index.set_inzh(animal, inzh)
                    self.report.fix("ИНЖ дописан в паспорт из акта выбытия")
            if animal is None:
                self.report.skip("Не найдено животное", self._title(sheet), row.number,
                                 f"ИНЖ {inzh or '—'}, инв. № {inv}")
                continue
            if id(animal) in self.disposals:
                self.report.skip("Повторный акт выбытия", self._title(sheet), row.number,
                                 f"инв. № {animal.inv_number} уже выбыло по акту {self.disposals[id(animal)]['act_number']}")
                continue

            if self.registry_status.get(id(animal)) == "in_herd":
                self.report.problem("В реестре «в стаде», но есть акт выбытия", self._title(sheet), row.number,
                                    f"инв. № {animal.inv_number}, акт {row['act']}; статус взят из акта")
            animal.status = DISPOSAL_STATUS[kind]
            self.disposals[id(animal)] = {
                "date": date,
                "kind": kind,
                "reason": row["reason"],
                "live_weight_kg": self._float(row, "weight", sheet),
                "act_number": str(row["act"]).strip() if not N.is_blank(row["act"]) else None,
            }
            self.index.set_end(animal, date)
            stats.imported += 1

        for holder in self.index.holder.values():
            animal = holder.animal
            if id(animal) in self.disposals or animal.status == AnimalStatus.in_herd:
                continue
            label = f"инв. № {animal.inv_number}, рождён {animal.birth_date:%d.%m.%Y}" \
                if animal.birth_date else f"инв. № {animal.inv_number}"
            if id(animal) not in self.restored:
                self.report.problem("Выбыло по реестру, но акта выбытия нет", self._title("registry"), None, label)
            elif animal.status == AnimalStatus.dead:
                self.report.problem("Телёнок не выжил, акта о гибели нет", self._title("calvings"), None, label)
            else:
                # Не выбывал и не погиб — значит, на ферме, просто не внесён в реестр
                animal.status = AnimalStatus.in_herd
                self.report.problem("Телёнок есть в журнале отёлов, но не внесён в реестр",
                                    self._title("calvings"), None, label)

    def load_inseminations(self) -> None:
        sheet = "inseminations"
        stats = self.report.stats(self._title(sheet))
        for row in self.sheets[sheet]:
            stats.rows += 1
            date = self._date(row, "date", sheet)
            if date is None:
                stats.skipped += 1
                continue
            cow = self._animal_by_inv(row, date, sheet)
            if cow is None:
                continue
            bull_id, bull_raw = self._bull(row["bull"], sheet, row.number)
            try:
                result = N.normalize_ultrasound(row["us_result"])
            except N.Unparsable as exc:
                self.report.problem("Не разобран результат УЗИ", self._title(sheet), row.number, str(exc))
                result = None
            self.inseminations.append((cow, {
                "date": date,
                "bull_id": bull_id,
                "bull_raw": bull_raw,
                "sexed_semen": N.normalize_yes(row["sexed"]),
                "technician": row["technician"],
                "detection_method": row["method"],
                "ultrasound_date": self._date(row, "us_date", sheet, required=False),
                "ultrasound_result": result,
            }))
            stats.imported += 1

    def _bull(self, raw, sheet: str, row_number: int) -> tuple[int | None, str | None]:
        try:
            match = self.bulls.resolve(raw)
        except N.Unparsable as exc:
            self.report.problem("Бык не найден в справочнике", self._title(sheet), row_number, str(exc))
            return None, str(raw)
        if match.by_name:
            self.report.fix("Бык опознан по кличке (без кода)")
        elif match.bull_id and not re.fullmatch(r"[0-9A-Z-]+", str(raw).strip()):
            self.report.fix("Запись быка «кличка + код» сведена к справочнику")
        return match.bull_id, None

    def link_parents(self) -> None:
        sheet = "registry"
        for holder in list(self.index.holder.values()):
            animal = holder.animal
            raw = self.raw_parents.get(id(animal))
            if raw is None:
                continue
            raw_mother, raw_father, row_number = raw
            if not N.is_blank(raw_mother):
                mother = self._resolve_mother(raw_mother, animal)
                later = self._mother_arrived_later(raw_mother, animal) if mother is None else None
                if later is not None:
                    # Номер есть, но корова с ним появилась на комплексе после рождения дочери
                    self.report.problem(
                        "Мать поступила на комплекс позже рождения дочери", self._title(sheet), row_number,
                        f"инв. № {animal.inv_number} рождена {animal.birth_date:%d.%m.%Y}, "
                        f"мать «{raw_mother}» поступила {later:%d.%m.%Y}",
                    )
                elif mother is None:
                    self.report.problem("Мать не найдена", self._title(sheet), row_number,
                                        f"инв. № {animal.inv_number}: мать «{raw_mother}»")
                else:
                    animal.mother = mother
            if not N.is_blank(raw_father):
                animal.father_id, _ = self._bull(raw_father, sheet, row_number)

        # Отец восстановленного телёнка — бык из последнего осеменения матери до отёла
        last_insemination: dict[int, list[tuple[dt.date, int | None]]] = defaultdict(list)
        for cow, data in self.inseminations:
            last_insemination[id(cow)].append((data["date"], data["bull_id"]))
        for cow, data, calf in self.calvings:
            if calf is None or calf.father_id is not None or id(calf) not in self.restored:
                continue
            window_start = data["date"] - dt.timedelta(days=300)
            candidates = [(d, b) for d, b in last_insemination[id(cow)] if window_start <= d < data["date"] and b]
            if candidates:
                calf.father_id = max(candidates)[1]
                self.report.fix("Отец телёнка восстановлен по журналу осеменений")

    def _resolve_mother(self, raw, child: Animal) -> Animal | None:
        if isinstance(raw, str) and not raw.strip().isdigit():
            try:
                inzh, _ = N.normalize_inzh(raw)
            except N.Unparsable:
                return None
            mother = self.index.by_inzh.get(inzh)
        else:
            mother = self.index.by_inv_on(N.parse_int(raw), child.birth_date)
        if mother is None or mother is child or mother.sex != Sex.female:
            return None
        return mother

    def _mother_arrived_later(self, raw, child: Animal) -> dt.date | None:
        """Дата поступления «матери», если номер указан верно, но она пришла уже после рождения дочери."""
        if child.birth_date is None or (isinstance(raw, str) and not raw.strip().isdigit()):
            return None
        holders = self.index.by_inv.get(N.parse_int(raw), [])
        starts = [h.start for h in holders if h.start and h.start > child.birth_date and h.animal.sex == Sex.female]
        return min(starts) if starts else None

    def flush_animals(self) -> None:
        self.db.flush()
        disposals = []
        for holder in self.index.holder.values():
            data = self.disposals.get(id(holder.animal))
            if data:
                disposals.append({"animal_id": holder.animal.id, **data})
        self._bulk(Disposal, disposals)

        calvings = []
        for cow, data, calf in self.calvings:
            calvings.append({"animal_id": cow.id, "calf_id": calf.id if calf else None, **data})
        self._number_lactations(calvings)
        self._bulk(Calving, calvings)
        self._bulk(Insemination, [{"animal_id": cow.id, **data} for cow, data in self.inseminations])

    def _number_lactations(self, calvings: list[dict]) -> None:
        by_cow: dict[int, list[dict]] = defaultdict(list)
        for c in calvings:
            by_cow[c["animal_id"]].append(c)
        for rows in by_cow.values():
            dates = sorted({c["date"] for c in rows})
            for c in rows:
                if c["lactation_number"] is None:
                    known = [r["lactation_number"] for r in rows if r["lactation_number"] and r["date"] < c["date"]]
                    c["lactation_number"] = (max(known) + 1) if known else dates.index(c["date"]) + 1

    def load_milk_tests(self) -> None:
        sheet = "milk_tests"
        stats = self.report.stats(self._title(sheet))
        rows, seen = [], set()
        for row in self.sheets[sheet]:
            stats.rows += 1
            date = self._date(row, "date", sheet)
            if date is None:
                stats.skipped += 1
                continue
            cow = self._animal_by_inv(row, date, sheet)
            if cow is None:
                continue
            if (cow.id, date) in seen:
                self.report.skip("Повтор контрольной дойки", self._title(sheet), row.number,
                                 f"инв. № {cow.inv_number} на {date:%d.%m.%Y}")
                continue
            seen.add((cow.id, date))
            milk = self._float(row, "milk", sheet)
            if milk is not None and not (0 < milk <= MAX_MILK_KG):
                self.report.problem("Нереальный удой: значение не загружено", self._title(sheet), row.number,
                                    f"инв. № {cow.inv_number}: {milk} кг")
                milk = None
            rows.append({
                "animal_id": cow.id,
                "date": date,
                "milk_kg": milk,
                "fat_pct": self._float(row, "fat", sheet),
                "protein_pct": self._float(row, "protein", sheet),
                "scc_thousand": self._float(row, "scc", sheet),
                "dim": self._inv(row, "dim"),
            })
            stats.imported += 1
        self._bulk(MilkTest, rows)

    def load_treatments(self) -> None:
        sheet = "treatments"
        stats = self.report.stats(self._title(sheet))
        rows = []
        for row in self.sheets[sheet]:
            stats.rows += 1
            date = self._date(row, "date", sheet)
            if date is None:
                stats.skipped += 1
                continue
            animal = self._treatment_animal(row, date)
            if animal is None:
                continue
            rows.append({
                "animal_id": animal.id,
                "date": date,
                "diagnosis": str(row["diagnosis"]).strip(),
                "drug": row["drug"],
                "dose": row["dose"],
                "route": row["route"],
                "course_days": self._inv(row, "course"),
                "milk_withdrawal_days": self._inv(row, "withdrawal"),
                "veterinarian": row["vet"],
            })
            stats.imported += 1
        self._bulk(Treatment, rows)

    def _treatment_animal(self, row: Row, date: dt.date) -> Animal | None:
        raw = row["animal"]
        sheet = self._title("treatments")
        if isinstance(raw, (int, float)):
            return self._animal_by_inv(row, date, "treatments", field="animal")
        text = str(raw).strip()
        number = re.match(r"^(\d+)\s*(.*)$", text)
        if number:
            animal = self.index.by_inv_on(int(number.group(1)), date)
            if animal is not None:
                self.report.fix("Животное в ветжурнале записано «номер + кличка» — опознано по номеру")
                return animal
        else:
            candidates = self.index.by_name_on(text, date)
            if len(candidates) > 1:
                candidates = self._narrow_by_diagnosis(candidates, str(row["diagnosis"]), date)
            if len(candidates) == 1:
                self.report.fix("Животное в ветжурнале опознано по кличке, дате и отёлам")
                return candidates[0]
            if len(candidates) > 1:
                numbers = ", ".join(str(a.inv_number) for a in candidates[:5])
                self.report.skip("Кличка неоднозначна — нужен номер", sheet, row.number,
                                 f"«{text}» на {date:%d.%m.%Y}: подходят инв. № {numbers}")
                return None
        self.report.skip("Не найдено животное", sheet, row.number, f"«{text}» на {date:%d.%m.%Y}")
        return None

    def _narrow_by_diagnosis(self, candidates: list[Animal], diagnosis: str, date: dt.date) -> list[Animal]:
        """Среди тёзок оставить тех, кому диагноз подходит по отёлам."""
        calved = {id(cow): [] for cow in candidates}
        for cow, data, _ in self.calvings:
            if id(cow) in calved:
                calved[id(cow)].append(data["date"])
        diagnosis = diagnosis.lower()
        if any(word in diagnosis for word in POSTPARTUM_DIAGNOSES):
            window = dt.timedelta(days=POSTPARTUM_DAYS)
            return [a for a in candidates if any(date - window <= d <= date for d in calved[id(a)])]
        if "мастит" in diagnosis:
            return [a for a in candidates if any(d <= date for d in calved[id(a)])]
        return candidates

    def load_vet_events(self) -> None:
        sheet = "vet_events"
        stats = self.report.stats(self._title(sheet))
        rows = []
        for row in self.sheets[sheet]:
            stats.rows += 1
            date = self._date(row, "date", sheet)
            inzh = self._inzh(row, sheet)
            animal = self.index.by_inzh.get(inzh) if inzh else None
            if date is None or animal is None:
                self.report.skip("Не найдено животное", self._title(sheet), row.number, f"ИНЖ {row['inzh']}")
                continue
            result, fixed = N.normalize_vet_result(row["result"])
            if fixed:
                self.report.fix("Результаты исследований сведены к «отрицательно/положительно»")
            rows.append({
                "animal_id": animal.id,
                "date": date,
                "event": str(row["event"]).strip(),
                "product": row["product"],
                "batch": str(row["batch"]) if row["batch"] is not None else None,
                "result": result,
            })
            stats.imported += 1
        self._bulk(VetEvent, rows)

    def load_movements(self) -> None:
        sheet = "movements"
        stats = self.report.stats(self._title(sheet))
        by_animal: dict[int, list[tuple[Row, dt.date, Animal]]] = defaultdict(list)
        for row in self.sheets[sheet]:
            stats.rows += 1
            date = self._date(row, "date", sheet)
            if date is None:
                stats.skipped += 1
                continue
            animal = self._animal_by_inv(row, date, sheet)
            if animal is not None:
                by_animal[animal.id].append((row, date, animal))

        rows = []
        for entries in by_animal.values():
            entries.sort(key=lambda e: (e[1], e[0].number))
            animal = entries[0][2]
            current = None  # где животное по предыдущим записям
            before_hospital = None
            for row, date, _ in entries:
                from_id = self._group_id(row["from"])
                to_id = self._group_id(row["to"])
                hospital_id = self.groups.get(HOSPITAL_GROUP)  # группа могла появиться только что
                reason = "" if N.is_blank(row["reason"]) else str(row["reason"]).strip()
                if from_id is None and current is not None:
                    from_id = current
                    self.report.fix("Пустое «Откуда» заполнено группой из предыдущего перемещения")
                if to_id is not None and to_id == hospital_id:
                    before_hospital = from_id
                if to_id is None and from_id == hospital_id:
                    # Отправку в госпиталь иногда не записывают — тогда «до лечения» = последняя известная группа
                    to_id = before_hospital or (current if current != hospital_id else None)
                    if to_id is not None:
                        self.report.fix("Возврат из госпиталя без «Куда» — в группу, где было до лечения")
                if to_id is None:
                    self.report.skip("Перемещение без «Куда»", self._title(sheet), row.number,
                                     f"инв. № {animal.inv_number} на {date:%d.%m.%Y} ({reason or 'без основания'})")
                    continue
                rows.append({
                    "animal_id": animal.id,
                    "date": date,
                    "from_group_id": from_id,
                    "to_group_id": to_id,
                    "reason": row["reason"],
                })
                current = to_id
                last_date = date
                stats.imported += 1

            if current is None or animal.status != AnimalStatus.in_herd:
                continue
            if animal.group_id is None:
                animal.group_id = current
                self.report.fix("Текущая группа взята из последнего перемещения")
            elif animal.group_id != current:
                # Реестр — текущее состояние, он свежее журнала: значит, перевод не записали
                group_names = {group_id: name for name, group_id in self.groups.items()}
                self.report.problem(
                    "Перевод не записан в журнал перемещений", self._title("movements"), None,
                    f"инв. № {animal.inv_number}: последнее перемещение — в «{group_names[current]}» "
                    f"{last_date:%d.%m.%Y}, а в реестре «{group_names[animal.group_id]}»",
                )
        self._bulk(Movement, rows)
        self.db.flush()

    def _bulk(self, model, rows: list[dict]) -> None:
        if rows:
            self.db.execute(insert(model), rows)

    def run(self) -> None:
        self.load_bulls()
        self.load_registry()
        self.load_calvings()
        self.load_disposals()
        self.load_inseminations()
        self.link_parents()
        self.flush_animals()
        self.load_milk_tests()
        self.load_treatments()
        self.load_vet_events()
        self.load_movements()


# Порядок важен для внешних ключей. Пользователи сохраняются.
HERD_TABLES = [AuditLog, MilkTest, Treatment, VetEvent, Movement, Disposal, Calving, Insemination]


def clear_herd(db: Session, *, commit: bool = True) -> None:
    """Удалить животных, журналы, группы и быков (пользователи остаются)."""
    for model in HERD_TABLES:
        db.execute(delete(model))
    db.execute(Animal.__table__.update().values(mother_id=None))
    db.execute(delete(Animal))
    db.execute(delete(HerdGroup))
    db.execute(delete(Bull))
    if commit:
        db.commit()


def run_import(
    db: Session,
    source: str | Path | bytes | BinaryIO,
    *,
    user: User | None = None,
    dry_run: bool = False,
    replace: bool = False,
) -> ImportReport:
    """Импорт книги Excel.

    Сначала проверяется сам файл — пока он не прочитан, база не меняется. Если в базе уже есть данные,
    загрузка возможна только с replace=True: старые данные удаляются в той же транзакции, что и загружаются
    новые, поэтому при любой ошибке база остаётся прежней. Пробный прогон (dry_run) работает и на
    непустой базе: всё выполняется и откатывается, возвращается только отчёт.
    """
    report = ImportReport()
    sheets, errors = read_workbook(source)  # WorkbookError — не Excel или повреждённый файл
    report.errors.extend(errors)
    if not sheets.get("registry"):
        report.errors.append(t("import.no_registry"))
        raise ImportFailed(report)

    has_data = bool(db.scalar(select(func.count(Animal.id))))
    if has_data and not (dry_run or replace):
        raise ImportConflict(t("import.not_empty"))

    try:
        if has_data:
            clear_herd(db, commit=False)
        Importer(db, sheets, report).run()
        if dry_run:
            db.rollback()
            return report
        # Одна запись в журнале об импорте целиком, а не по каждой из ~80 тыс. строк
        db.add(AuditLog(
            user_id=user.id if user else None,
            user_name=user.full_name if user else "импорт из Excel",
            user_role=user.role.value if user else None,
            action="import",
            entity="import",
            entity_id=0,
            changes=report.as_dict(),
        ))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return report
