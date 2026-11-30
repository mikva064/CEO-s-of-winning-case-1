"""Кэш тяжёлых отчётов по стаду.

Сводка, задачи, аналитика считаются по всему стаду — на слабом сервере это 10–20 секунд.
Данные меняются редко (несколько записей в час), поэтому результат запоминается до первой записи:
любое изменение в базе (через сессию SQLAlchemy) сбрасывает весь кэш.

Кэш живёт в памяти процесса — рассчитан на один процесс сервера (uvicorn без --workers).
"""

import functools
import threading
from collections.abc import Callable
from typing import TypeVar

from sqlalchemy import event
from sqlalchemy.orm import Session

from app import i18n

F = TypeVar("F", bound=Callable)

MAX_ENTRIES = 256
_CHANGED = "cache_data_changed"

_version = 0
_store: dict[tuple, tuple[int, object]] = {}
_lock = threading.Lock()


def clear() -> None:
    global _version
    with _lock:
        _version += 1
        _store.clear()


@event.listens_for(Session, "before_flush")
def _flushing(session: Session, _context, _instances) -> None:
    if session.new or session.dirty or session.deleted:
        session.info[_CHANGED] = True


@event.listens_for(Session, "do_orm_execute")
def _bulk_statement(state) -> None:
    # delete(...)/update(...) без загрузки объектов (очистка стада перед импортом и т. п.)
    if state.is_insert or state.is_update or state.is_delete:
        state.session.info[_CHANGED] = True


@event.listens_for(Session, "after_commit")
def _committed(session: Session) -> None:
    if session.info.pop(_CHANGED, False):
        clear()


@event.listens_for(Session, "after_rollback")
def _rolled_back(session: Session) -> None:
    session.info.pop(_CHANGED, None)


def _has_pending_changes(db: Session) -> bool:
    return bool(db.info.get(_CHANGED) or db.new or db.dirty or db.deleted)


def cached(func: F) -> F:
    """Запоминает результат func(db, *args, **kwargs) для текущего языка до следующей записи в базу.
    Результат общий для всех вызывающих — его нельзя изменять."""

    @functools.wraps(func)
    def wrapper(db: Session, *args, **kwargs):
        if _has_pending_changes(db):
            return func(db, *args, **kwargs)  # в сессии несохранённые изменения — считаем как есть
        try:
            key = (func.__module__, func.__qualname__, i18n.lang(), args, tuple(sorted(kwargs.items())))
            hash(key)
        except TypeError:
            return func(db, *args, **kwargs)
        version = _version
        hit = _store.get(key)
        if hit is not None and hit[0] == version:
            return hit[1]
        value = func(db, *args, **kwargs)
        with _lock:
            if version == _version:  # пока считали, данные не менялись
                if len(_store) >= MAX_ENTRIES:
                    _store.clear()
                _store[key] = (version, value)
        return value

    return wrapper  # type: ignore[return-value]
