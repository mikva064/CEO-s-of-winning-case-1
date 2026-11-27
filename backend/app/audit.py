"""Журнал изменений: каждое создание, правка и удаление через API оставляет запись."""

import datetime as dt
import enum
from typing import Any

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models import Animal, AuditLog, User

_SKIP_FIELDS = {"created_at", "updated_at", "password_hash"}


def _to_json(value: Any) -> Any:
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, enum.Enum):
        return value.value
    return value


def snapshot(obj: Any) -> dict[str, Any]:
    """Значения всех колонок объекта в JSON-совместимом виде."""
    return {
        attr.key: _to_json(getattr(obj, attr.key))
        for attr in inspect(obj).mapper.column_attrs
        if attr.key not in _SKIP_FIELDS
    }


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, list[Any]]:
    """Изменившиеся поля в виде {поле: [было, стало]}."""
    return {key: [before.get(key), value] for key, value in after.items() if before.get(key) != value}


def record(
    db: Session,
    user: User | None,
    action: str,
    obj: Any,
    changes: dict[str, Any],
) -> AuditLog:
    animal_id = obj.id if isinstance(obj, Animal) else getattr(obj, "animal_id", None)
    entry = AuditLog(
        user_id=user.id if user else None,
        user_name=user.full_name if user else "система",
        user_role=user.role.value if user else None,
        action=action,
        entity=obj.__tablename__,
        entity_id=obj.id,
        animal_id=animal_id,
        changes=changes,
    )
    db.add(entry)
    return entry
