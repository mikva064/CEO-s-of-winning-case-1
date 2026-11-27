"""Модель данных цифрового паспорта.

Центр модели — `Animal` (реестр). Всё, что происходит с животным, хранится
отдельными журналами событий, каждый со ссылкой на животное:
осеменения, отёлы, контрольные дойки, лечение, ветмероприятия, перемещения,
выбытие. Паспорт собирается из этих журналов, а не хранится копией.
"""

from __future__ import annotations

import datetime as dt
import enum

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Role(str, enum.Enum):
    zootechnician = "zootechnician"
    veterinarian = "veterinarian"
    operator = "operator"
    manager = "manager"
    admin = "admin"


class Sex(str, enum.Enum):
    female = "female"
    male = "male"


class AnimalStatus(str, enum.Enum):
    in_herd = "in_herd"
    sold = "sold"
    culled = "culled"
    dead = "dead"
    disposed = "disposed"  # выбыло, вид выбытия не указан


class DisposalKind(str, enum.Enum):
    sale = "sale"
    cull = "cull"
    death = "death"


DISPOSAL_STATUS = {
    DisposalKind.sale: AnimalStatus.sold,
    DisposalKind.cull: AnimalStatus.culled,
    DisposalKind.death: AnimalStatus.dead,
}


class UltrasoundResult(str, enum.Enum):
    pregnant = "pregnant"
    open = "open"


def _enum(cls: type[enum.Enum]) -> SAEnum:
    # Храним значения строками: одинаково работает в SQLite и PostgreSQL
    # и не требует миграций типа при добавлении нового значения.
    return SAEnum(
        cls,
        native_enum=False,
        length=32,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
    )


def _now_column() -> Mapped[dt.datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    full_name: Mapped[str] = mapped_column(String(128))
    role: Mapped[Role] = mapped_column(_enum(Role))
    password_hash: Mapped[str] = mapped_column(String(256))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = _now_column()


class HerdGroup(Base):
    """Производственная группа: телята, ремонтные тёлки, дойное стадо, сухостой…"""

    __tablename__ = "herd_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    description: Mapped[str | None] = mapped_column(String(256))


class Bull(Base):
    """Бык-производитель (семя). Отцом животного в паспорте указывается бык."""

    __tablename__ = "bulls"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str | None] = mapped_column(String(64))
    breed: Mapped[str | None] = mapped_column(String(64))
    supplier: Mapped[str | None] = mapped_column(String(128))
    country: Mapped[str | None] = mapped_column(String(64))


class Animal(Base):
    __tablename__ = "animals"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Инвентарный номер (ошейник, система доения) после выбытия животного
    # выдаётся снова, поэтому он уникален только среди животных в стаде.
    # Постоянный идентификатор — ИНЖ.
    inv_number: Mapped[int] = mapped_column(Integer, index=True)
    inzh: Mapped[str | None] = mapped_column(String(20), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(64))
    sex: Mapped[Sex] = mapped_column(_enum(Sex))
    breed: Mapped[str | None] = mapped_column(String(64))
    birth_date: Mapped[dt.date | None] = mapped_column(Date)

    mother_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id"), index=True)
    father_id: Mapped[int | None] = mapped_column(ForeignKey("bulls.id"))

    # "собственное" или например "импорт, Германия"
    origin: Mapped[str | None] = mapped_column(String(128))
    # Номер животного в стране происхождения (для импортного скота)
    origin_country_number: Mapped[str | None] = mapped_column(String(32))
    arrival_date: Mapped[dt.date | None] = mapped_column(Date)

    group_id: Mapped[int | None] = mapped_column(ForeignKey("herd_groups.id"), index=True)
    status: Mapped[AnimalStatus] = mapped_column(
        _enum(AnimalStatus), default=AnimalStatus.in_herd, index=True
    )
    note: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[dt.datetime] = _now_column()
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    mother: Mapped[Animal | None] = relationship(remote_side=[id], foreign_keys=[mother_id])
    father: Mapped[Bull | None] = relationship()
    group: Mapped[HerdGroup | None] = relationship()

    inseminations: Mapped[list[Insemination]] = relationship(
        back_populates="animal", order_by="Insemination.date", cascade="all, delete-orphan"
    )
    calvings: Mapped[list[Calving]] = relationship(
        back_populates="animal",
        foreign_keys="Calving.animal_id",
        order_by="Calving.date",
        cascade="all, delete-orphan",
    )
    milk_tests: Mapped[list[MilkTest]] = relationship(
        back_populates="animal", order_by="MilkTest.date", cascade="all, delete-orphan"
    )
    treatments: Mapped[list[Treatment]] = relationship(
        back_populates="animal", order_by="Treatment.date", cascade="all, delete-orphan"
    )
    vet_events: Mapped[list[VetEvent]] = relationship(
        back_populates="animal", order_by="VetEvent.date", cascade="all, delete-orphan"
    )
    movements: Mapped[list[Movement]] = relationship(
        back_populates="animal", order_by="Movement.date", cascade="all, delete-orphan"
    )
    disposal: Mapped[Disposal | None] = relationship(
        back_populates="animal", uselist=False, cascade="all, delete-orphan"
    )


class Insemination(Base):
    __tablename__ = "inseminations"
    __table_args__ = (Index("ix_inseminations_animal_date", "animal_id", "date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id"))
    date: Mapped[dt.date] = mapped_column(Date)
    bull_id: Mapped[int | None] = mapped_column(ForeignKey("bulls.id"))
    # Исходная запись быка, если её не удалось сопоставить со справочником
    bull_raw: Mapped[str | None] = mapped_column(String(64))
    sexed_semen: Mapped[bool | None] = mapped_column(Boolean)
    technician: Mapped[str | None] = mapped_column(String(128))
    detection_method: Mapped[str | None] = mapped_column(String(64))
    ultrasound_date: Mapped[dt.date | None] = mapped_column(Date)
    ultrasound_result: Mapped[UltrasoundResult | None] = mapped_column(_enum(UltrasoundResult))
    created_at: Mapped[dt.datetime] = _now_column()

    animal: Mapped[Animal] = relationship(back_populates="inseminations")
    bull: Mapped[Bull | None] = relationship()


class Calving(Base):
    __tablename__ = "calvings"
    __table_args__ = (Index("ix_calvings_animal_date", "animal_id", "date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id"))
    date: Mapped[dt.date] = mapped_column(Date)
    lactation_number: Mapped[int | None] = mapped_column(Integer)
    ease: Mapped[str | None] = mapped_column(String(64))
    calf_sex: Mapped[Sex | None] = mapped_column(_enum(Sex))
    calf_weight_kg: Mapped[float | None] = mapped_column(Float)
    calf_id: Mapped[int | None] = mapped_column(ForeignKey("animals.id"))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _now_column()

    animal: Mapped[Animal] = relationship(back_populates="calvings", foreign_keys=[animal_id])
    calf: Mapped[Animal | None] = relationship(foreign_keys=[calf_id])


class MilkTest(Base):
    """Контрольная дойка: суточный удой и показатели качества молока."""

    __tablename__ = "milk_tests"
    __table_args__ = (UniqueConstraint("animal_id", "date", name="uq_milk_tests_animal_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id"), index=True)
    date: Mapped[dt.date] = mapped_column(Date, index=True)
    milk_kg: Mapped[float | None] = mapped_column(Float)
    fat_pct: Mapped[float | None] = mapped_column(Float)
    protein_pct: Mapped[float | None] = mapped_column(Float)
    scc_thousand: Mapped[float | None] = mapped_column(Float)  # соматические клетки, тыс./мл
    dim: Mapped[int | None] = mapped_column(Integer)  # день лактации
    created_at: Mapped[dt.datetime] = _now_column()

    animal: Mapped[Animal] = relationship(back_populates="milk_tests")


class Treatment(Base):
    """Ветжурнал: заболевание и лечение."""

    __tablename__ = "treatments"
    __table_args__ = (Index("ix_treatments_animal_date", "animal_id", "date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id"))
    date: Mapped[dt.date] = mapped_column(Date, index=True)
    diagnosis: Mapped[str] = mapped_column(String(128))
    drug: Mapped[str | None] = mapped_column(String(128))
    dose: Mapped[str | None] = mapped_column(String(64))
    route: Mapped[str | None] = mapped_column(String(64))
    course_days: Mapped[int | None] = mapped_column(Integer)
    milk_withdrawal_days: Mapped[int | None] = mapped_column(Integer)
    veterinarian: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[dt.datetime] = _now_column()

    animal: Mapped[Animal] = relationship(back_populates="treatments")

    @property
    def milk_withdrawal_until(self) -> dt.date | None:
        """Последний день, когда молоко нельзя сдавать (считаем от последнего дня курса)."""
        if not self.milk_withdrawal_days:
            return None
        last_course_day = self.date + dt.timedelta(days=max(self.course_days or 1, 1) - 1)
        return last_course_day + dt.timedelta(days=self.milk_withdrawal_days)


class VetEvent(Base):
    """Ветмероприятия: вакцинации, обработки, исследования."""

    __tablename__ = "vet_events"
    __table_args__ = (Index("ix_vet_events_animal_date", "animal_id", "date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id"))
    date: Mapped[dt.date] = mapped_column(Date)
    event: Mapped[str] = mapped_column(String(128))
    product: Mapped[str | None] = mapped_column(String(256))
    batch: Mapped[str | None] = mapped_column(String(64))
    result: Mapped[str | None] = mapped_column(String(128))
    performed_by: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[dt.datetime] = _now_column()

    animal: Mapped[Animal] = relationship(back_populates="vet_events")


class Movement(Base):
    __tablename__ = "movements"
    __table_args__ = (Index("ix_movements_animal_date", "animal_id", "date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id"))
    date: Mapped[dt.date] = mapped_column(Date)
    from_group_id: Mapped[int | None] = mapped_column(ForeignKey("herd_groups.id"))
    to_group_id: Mapped[int] = mapped_column(ForeignKey("herd_groups.id"))
    reason: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[dt.datetime] = _now_column()

    animal: Mapped[Animal] = relationship(back_populates="movements")
    from_group: Mapped[HerdGroup | None] = relationship(foreign_keys=[from_group_id])
    to_group: Mapped[HerdGroup] = relationship(foreign_keys=[to_group_id])


class Disposal(Base):
    __tablename__ = "disposals"

    id: Mapped[int] = mapped_column(primary_key=True)
    animal_id: Mapped[int] = mapped_column(ForeignKey("animals.id"), unique=True)
    date: Mapped[dt.date] = mapped_column(Date)
    kind: Mapped[DisposalKind] = mapped_column(_enum(DisposalKind))
    reason: Mapped[str | None] = mapped_column(String(256))
    live_weight_kg: Mapped[float | None] = mapped_column(Float)
    act_number: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[dt.datetime] = _now_column()

    animal: Mapped[Animal] = relationship(back_populates="disposal")


class AuditLog(Base):
    """Журнал изменений: кто, когда и что внёс. Пишется на каждое изменение через API."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # Имя и роль дублируются, чтобы журнал читался даже после удаления пользователя
    user_name: Mapped[str | None] = mapped_column(String(128))
    user_role: Mapped[str | None] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(16))  # create | update | delete
    entity: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[int] = mapped_column(Integer)
    animal_id: Mapped[int | None] = mapped_column(Integer, index=True)
    changes: Mapped[dict] = mapped_column(JSON, default=dict)
