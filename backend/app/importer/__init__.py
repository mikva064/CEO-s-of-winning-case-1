"""Перенос существующих данных из Excel (9 листов, которые службы ведут по-своему)."""

from app.importer.loader import run_import

__all__ = ["run_import"]
