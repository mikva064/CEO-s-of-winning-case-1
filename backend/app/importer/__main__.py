"""Импорт из Excel из командной строки.

    python -m app.importer "Кейс 1. Набор данных.xlsx" --dry-run   # только отчёт, база не меняется
    python -m app.importer "Кейс 1. Набор данных.xlsx" --reset     # заменить животных и журналы данными из файла

Файл проверяется до того, как что-то удаляется. Замена выполняется одной транзакцией:
если файл не подходит или загрузка упала, в базе остаются прежние данные.
"""

import argparse
import json
import sys
import time

from app.db import Base, SessionLocal, engine
from app.importer.excel import WorkbookError
from app.importer.loader import ImportConflict, ImportFailed, clear_herd, run_import
from app.seed import ensure_users

__all__ = ["clear_herd", "main"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", help="файл .xlsx")
    parser.add_argument("--reset", action="store_true", help="заменить животных и журналы данными из файла (пользователи остаются)")
    parser.add_argument("--dry-run", action="store_true", help="ничего не записывать, только показать отчёт")
    parser.add_argument("--json", metavar="FILE", help="сохранить полный отчёт в JSON")
    args = parser.parse_args()

    Base.metadata.create_all(engine)
    started = time.perf_counter()
    with SessionLocal() as db:
        ensure_users(db)
        try:
            report = run_import(db, args.path, dry_run=args.dry_run, replace=args.reset)
        except ImportFailed as exc:
            print(exc, file=sys.stderr)
            for error in exc.report.errors:
                print(f"  — {error}", file=sys.stderr)
            return 1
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
