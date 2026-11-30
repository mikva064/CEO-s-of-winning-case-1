"""Кэш тяжёлых отчётов по стаду.

Сводка, задачи и аналитика пересчитывают всё стадо (2–3 с на 2 600 голов). Пока в базе ничего
не меняется, результат один и тот же, поэтому он хранится в памяти процесса до первой записи.

Признак «данные изменились» — последняя запись журнала изменений (`audit_log`): каждое создание,
правка и удаление через API и каждый импорт Excel пишутся туда. Ключ — (id, время) последней
записи: после импорта с --reset номера могут начаться заново, а время — нет.

Кэш общий для всех ролей: отчёты по стаду одинаковы для всех вошедших сотрудников.
Язык входит в ключ — выводы аналитики формулируются на языке запроса.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any, TypeVar

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import i18n
from app.models import AuditLog

T = TypeVar("T")

_lock = threading.Lock()
_version: tuple | None = None
_store: dict[tuple, Any] = {}
# Пока один запрос считает отчёт, такой же запрос ждёт его, а не считает второй раз
_key_locks: dict[tuple, threading.Lock] = {}
enabled = True


def data_version(db: Session) -> tuple:
    row = db.execute(select(func.max(AuditLog.id), func.max(AuditLog.created_at))).one()
    return (row[0], row[1])


def cached(db: Session, name: str, args: tuple, compute: Callable[[], T]) -> T:
    """Вернуть отчёт `name(args)` из кэша или посчитать и запомнить."""
    global _version
    if not enabled:
        return compute()
    version = data_version(db)
    key = (name, args, i18n.lang())
    with _lock:
        if version != _version:
            _store.clear()
            _key_locks.clear()
            _version = version
        if key in _store:
            return _store[key]
        key_lock = _key_locks.setdefault(key, threading.Lock())
    with key_lock:
        with _lock:
            if _version == version and key in _store:
                return _store[key]
        value = compute()
        with _lock:
            if _version == version:
                _store[key] = value
        return value


def clear() -> None:
    global _version
    with _lock:
        _store.clear()
        _key_locks.clear()
        _version = None
