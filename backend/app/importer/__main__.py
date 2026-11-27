"""Импорт из Excel из командной строки.

    python -m app.importer "Кейс 1. Набор данных.xlsx" --dry-run   # только отчёт
    python -m app.importer "Кейс 1. Набор данных.xlsx" --reset     # очистить учёт и загрузить
"""

import argparse
import json
import sys
import time

from sqlalchemy import delete

from app.db import Base, SessionLocal, engine
from app.importer.loader import ImportConflict, run_import
from app.importer.excel import WorkbookError
from app.models import (
    Animal,
    AuditLog,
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

# Порядок важен для внешних ключей. Пользователи сохраняются.
_HERD_TABLES = [AuditLog, MilkTest, Treatment, VetEvent, Movement, Disposal, Calving, Insemination]


def clear_herd(db) -> None:
    for model in _HERD_TABLES:
        db.execute(delete(model))
    db.execute(Animal.__table__.update().values(mother_id=None))
    db.execute(delete(Animal))
    db.execute(delete(HerdGroup))
    db.execute(delete(Bull))
    db.commit()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", help="файл .xlsx")
    parser.add_argument("--reset", action="store_true", help="удалить животных и журналы перед загрузкой (пользователи остаются)")
    parser.add_argument("--dry-run", action="store_true", help="ничего не записывать, только показать отчёт")
    parser.add_argument("--json", metavar="FILE", help="сохранить полный отчёт в JSON")
    args = parser.parse_args()

    Base.metadata.create_all(engine)
    started = time.perf_counter()
    with SessionLocal() as db:
        if args.reset and not args.dry_run:
            clear_herd(db)
        ensure_users(db)
        try:
            report = run_import(db, args.path, dry_run=args.dry_run)
        except (ImportConflict, WorkbookError) as exc:
            print(exc, file=sys.stderr)
            return 1

    print(report.as_text())
    print(f"\nВремя: {time.perf_counter() - started:.1f} с" + ("  (пробный прогон, база не изменена)" if args.dry_run else ""))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(report.as_dict(), f, ensure_ascii=False, indent=2, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
