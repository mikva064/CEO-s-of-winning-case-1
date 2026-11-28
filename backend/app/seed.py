"""Демо-данные для показа прототипа без импорта Excel.

    python -m app.seed          # заполнить пустую базу
    python -m app.seed --reset  # удалить всё и заполнить заново

Даты считаются от сегодняшнего дня, поэтому задачи, сроки ожидания по молоку
и пропуски всегда выглядят актуально. Пароль всех демо-пользователей —
DEMO_PASSWORD из .env (см. .env.example).
"""

import argparse
import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import settings
from app.db import Base, SessionLocal, engine
from app.models import (
    Animal,
    AnimalStatus,
    Bull,
    Calving,
    Disposal,
    DisposalKind,
    HerdGroup,
    Insemination,
    MilkTest,
    Movement,
    Role,
    Sex,
    Treatment,
    UltrasoundResult,
    User,
    VetEvent,
)
from app.security import hash_password

TODAY = dt.date.today()


def ago(days: int) -> dt.date:
    return TODAY - dt.timedelta(days=days)


GROUPS = [
    "Телята до 3 мес",
    "Бычки на откорм",
    "Ремонтные тёлки",
    "Нетели",
    "Раздой",
    "Дойное стадо",
    "Сухостой",
    "Родильное отделение",
    "Карантин",
]

USERS = [
    ("zootech", "Ахметов Б.", Role.zootechnician),
    ("vet", "Жумабаев Е.", Role.veterinarian),
    ("operator", "Иванова Т.", Role.operator),
    ("manager", "Руководитель комплекса", Role.manager),
    ("admin", "Администратор", Role.admin),
]


class Seeder:
    def __init__(self, db: Session):
        self.db = db
        self.users: dict[str, User] = {}
        self.groups: dict[str, HerdGroup] = {}
        self.bulls: dict[str, Bull] = {}

    def add(self, obj, by: str | None = None):
        """Добавить запись и оставить след в журнале изменений от имени сотрудника."""
        self.db.add(obj)
        self.db.flush()
        user = self.users.get(by) if by else None
        if not isinstance(obj, User):
            audit.record(self.db, user, "create", obj, audit.snapshot(obj))
        return obj

    def reference(self) -> None:
        for username, full_name, role in USERS:
            self.users[username] = self.add(
                User(
                    username=username,
                    full_name=full_name,
                    role=role,
                    password_hash=hash_password(settings.demo_password),
                )
            )
        for name in GROUPS:
            self.groups[name] = self.add(HerdGroup(name=name), "zootech")
        for code, name, supplier, country in [
            ("011HO14592", "Rinaldo", "Alta Genetics", "Нидерланды"),
            ("200HO11873", "Maverick", "Semex", "Канада"),
            ("KZ-HO-0502", "Қыран", "Племпредприятие", "Казахстан"),
        ]:
            self.bulls[code] = self.add(
                Bull(code=code, name=name, breed="Голштинская", supplier=supplier, country=country),
                "zootech",
            )

    def animal(self, **fields) -> Animal:
        group = fields.pop("group", None)
        if group:
            fields["group_id"] = self.groups[group].id
        fields.setdefault("breed", "Голштинская")
        return self.add(Animal(**fields), "zootech")

    def milk_tests(self, cow: Animal, calving_date: dt.date, days_ago: list[int], base: float) -> None:
        for index, d in enumerate(days_ago):
            test_date = ago(d)
            self.add(
                MilkTest(
                    animal_id=cow.id,
                    date=test_date,
                    milk_kg=round(base + 6 - abs(index - 2) * 2.1, 1),
                    fat_pct=round(3.7 + index * 0.04, 2),
                    protein_pct=round(3.2 + index * 0.02, 2),
                    scc_thousand=110 + index * 15,
                    dim=(test_date - calving_date).days,
                ),
                "operator",
            )

    def herd(self) -> None:
        maverick = self.bulls["200HO11873"]
        rinaldo = self.bulls["011HO14592"]
        kyran = self.bulls["KZ-HO-0502"]

        # 1001 Зорька — импортная корова с полной историей и одним пропуском дойки
        zorka = self.animal(
            inv_number=1001,
            inzh="KZT146509510",
            name="Зорька",
            sex=Sex.female,
            birth_date=ago(6 * 365),
            origin="импорт, Германия",
            origin_country_number="DE 014 138777999",
            arrival_date=ago(4 * 365),
            group="Дойное стадо",
        )
        self.add(Movement(animal_id=zorka.id, date=ago(4 * 365), to_group_id=self.groups["Карантин"].id, reason="поступление"), "zootech")
        self.add(Movement(animal_id=zorka.id, date=ago(4 * 365 - 30), from_group_id=self.groups["Карантин"].id, to_group_id=self.groups["Дойное стадо"].id, reason="окончание карантина"), "zootech")
        self.add(Insemination(animal_id=zorka.id, date=ago(470), bull_id=maverick.id, technician="Ахметов Б.", detection_method="наблюдение", ultrasound_date=ago(438), ultrasound_result=UltrasoundResult.pregnant), "zootech")
        calf = self.animal(inv_number=1301, inzh="KZT190000001", name="Звёздочка", sex=Sex.female, birth_date=ago(190), mother_id=zorka.id, father_id=maverick.id, origin="собственное", group="Телята до 3 мес")
        self.add(Calving(animal_id=zorka.id, date=ago(190), lactation_number=3, ease="лёгкий", calf_sex=Sex.female, calf_weight_kg=36, calf_id=calf.id), "operator")
        self.add(Insemination(animal_id=zorka.id, date=ago(115), bull_id=kyran.id, technician="Ахметов Б.", detection_method="синхронизация", ultrasound_date=ago(82), ultrasound_result=UltrasoundResult.pregnant), "zootech")
        self.add(VetEvent(animal_id=zorka.id, date=ago(75), event="Вакцинация против ящура", product="Вакцина против ящура инактив. (О, А, Азия-1)", batch="21-22", performed_by="Жумабаев Е."), "vet")
        # Пропущена одна контрольная дойка (между 120 и 60 днями назад)
        # Промежуток 120 → 55 дней (65 > 62) при любой сегодняшней дате включает целый месяц без дойки
        self.milk_tests(zorka, ago(190), [175, 145, 120, 55, 25], base=31)

        # 1002 Бурёнка — дочь Зорьки, первотёлка, сейчас на лечении (молоко не сдавать)
        burenka = self.animal(
            inv_number=1002,
            inzh="KZT167533120",
            name="Бурёнка",
            sex=Sex.female,
            birth_date=ago(3 * 365),
            mother_id=zorka.id,
            father_id=rinaldo.id,
            origin="собственное",
            group="Раздой",
        )
        self.add(Insemination(animal_id=burenka.id, date=ago(320), bull_id=rinaldo.id, sexed_semen=True, technician="Ахметов Б.", detection_method="наблюдение", ultrasound_date=ago(288), ultrasound_result=UltrasoundResult.pregnant), "zootech")
        self.add(Calving(animal_id=burenka.id, date=ago(40), lactation_number=1, ease="с помощью", calf_sex=Sex.male), "operator")
        self.add(Treatment(animal_id=burenka.id, date=ago(3), diagnosis="Мастит клинический", drug="Цефтиофур", dose="1 мл/50 кг", route="в/м", course_days=3, milk_withdrawal_days=4, veterinarian="Жумабаев Е."), "vet")
        self.milk_tests(burenka, ago(40), [28, 5], base=24)

        # 1003 Ласточка — ремонтная тёлка, ждёт УЗИ
        lastochka = self.animal(inv_number=1003, inzh="KZT159652631", name="Ласточка", sex=Sex.female, birth_date=ago(15 * 30), mother_id=zorka.id, father_id=maverick.id, origin="собственное", group="Ремонтные тёлки")
        self.add(Insemination(animal_id=lastochka.id, date=ago(35), bull_id=kyran.id, technician="Сейткали Н.", detection_method="наблюдение"), "zootech")

        # 1004 — бычок без ИНЖ и без отца в учёте
        self.animal(inv_number=1004, name=None, sex=Sex.male, birth_date=ago(60), mother_id=burenka.id, origin="собственное", group="Бычки на откорм")

        # 1005 — выбракованная корова
        culled = self.animal(inv_number=1005, inzh="KZT183538544", name="Wilma", sex=Sex.female, birth_date=ago(7 * 365), origin="импорт, Германия", origin_country_number="DE 013 663981690", arrival_date=ago(4 * 365), group="Дойное стадо")
        self.add(Disposal(animal_id=culled.id, date=ago(100), kind=DisposalKind.cull, reason="хромота", live_weight_kg=540, act_number="17/25"), "zootech")
        culled.status = AnimalStatus.culled

        # 1006 Майка — скоро отёл, а в сухостой ещё не переведена
        maika = self.animal(inv_number=1006, inzh="KZT154869791", name="Майка", sex=Sex.female, birth_date=ago(5 * 365), origin="импорт, Германия", origin_country_number="DE 011 350739724", arrival_date=ago(4 * 365), group="Дойное стадо")
        self.add(Calving(animal_id=maika.id, date=ago(400), lactation_number=2, ease="лёгкий", calf_sex=Sex.male, calf_weight_kg=40), "operator")
        self.add(Insemination(animal_id=maika.id, date=ago(273), bull_id=rinaldo.id, technician="Ахметов Б.", detection_method="синхронизация", ultrasound_date=ago(240), ultrasound_result=UltrasoundResult.pregnant), "zootech")
        self.milk_tests(maika, ago(400), [370, 340, 310, 280, 250], base=28)

        # 1007 Ромашка — после эндометрита 4 неудачных осеменения подряд (кандидат на выбраковку)
        romashka = self.animal(inv_number=1007, inzh="KZT171204556", name="Ромашка", sex=Sex.female, birth_date=ago(4 * 365), origin="покупка", arrival_date=ago(3 * 365), group="Дойное стадо")
        romashka_calving = ago(280)
        self.add(Calving(animal_id=romashka.id, date=romashka_calving, lactation_number=2, ease="тяжёлый", calf_sex=Sex.male, calf_weight_kg=41), "operator")
        self.add(Treatment(animal_id=romashka.id, date=ago(270), diagnosis="Эндометрит острый", drug="Окситоцин", course_days=5, milk_withdrawal_days=3, veterinarian="Жумабаев Е."), "vet")
        for days, bull in ((220, kyran), (199, maverick), (160, rinaldo), (138, kyran)):
            self.add(Insemination(animal_id=romashka.id, date=ago(days), bull_id=bull.id, technician="Сейткали Н.", detection_method="наблюдение", ultrasound_date=ago(days - 32), ultrasound_result=UltrasoundResult.open), "zootech")
        self.milk_tests(romashka, romashka_calving, [250, 190, 130, 70, 10], base=25)

        # 1008 Сауле — соматика растёт третью дойку подряд: ранний риск мастита
        saule = self.animal(inv_number=1008, inzh="KZT138860214", name="Сауле", sex=Sex.female, birth_date=ago(5 * 365), origin="покупка", arrival_date=ago(3 * 365), group="Дойное стадо")
        saule_calving = ago(120)
        self.add(Calving(animal_id=saule.id, date=saule_calving, lactation_number=3, ease="лёгкий", calf_sex=Sex.female, calf_weight_kg=37), "operator")
        for days, milk, scc in ((90, 36.2, 150), (60, 34.8, 280), (30, 29.1, 520)):
            test_date = ago(days)
            self.add(MilkTest(animal_id=saule.id, date=test_date, milk_kg=milk, fat_pct=3.9, protein_pct=3.3, scc_thousand=scc, dim=(test_date - saule_calving).days), "operator")


def ensure_users(db: Session) -> None:
    """Создать демо-пользователей, если в базе ещё никого нет."""
    if db.scalar(select(User.id).limit(1)) is not None:
        return
    for username, full_name, role in USERS:
        db.add(User(username=username, full_name=full_name, role=role,
                    password_hash=hash_password(settings.demo_password)))
    db.commit()


def run(reset: bool) -> None:
    if reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if db.scalar(select(User.id).limit(1)) is not None:
            print("В базе уже есть данные. Запустите с --reset, чтобы пересоздать.")
            return
        seeder = Seeder(db)
        seeder.reference()
        seeder.herd()
        db.commit()
    print("Демо-данные загружены. Логины:", ", ".join(u for u, _, _ in USERS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="удалить все данные перед заполнением")
    run(parser.parse_args().reset)
