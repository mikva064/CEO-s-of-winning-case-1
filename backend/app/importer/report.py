"""Отчёт об импорте: что загружено, что исправлено автоматически, что требует ручной проверки."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field

MAX_EXAMPLES = 20


@dataclass
class Problem:
    sheet: str
    row: int | None
    message: str


@dataclass
class SheetStats:
    rows: int = 0
    imported: int = 0
    skipped: int = 0


@dataclass
class ImportReport:
    sheets: dict[str, SheetStats] = field(default_factory=lambda: defaultdict(SheetStats))
    # Автоматические исправления: «вид исправления» → количество
    fixes: Counter = field(default_factory=Counter)
    # Требует внимания человека: «вид проблемы» → количество и примеры
    problem_counts: Counter = field(default_factory=Counter)
    problem_examples: dict[str, list[Problem]] = field(default_factory=lambda: defaultdict(list))
    restored_animals: int = 0
    errors: list[str] = field(default_factory=list)

    def stats(self, sheet: str) -> SheetStats:
        return self.sheets[sheet]

    def fix(self, kind: str, count: int = 1) -> None:
        self.fixes[kind] += count

    def problem(self, kind: str, sheet: str, row: int | None, message: str) -> None:
        self.problem_counts[kind] += 1
        examples = self.problem_examples[kind]
        if len(examples) < MAX_EXAMPLES:
            examples.append(Problem(sheet, row, message))

    def skip(self, kind: str, sheet: str, row: int | None, message: str) -> None:
        self.sheets[sheet].skipped += 1
        self.problem(kind, sheet, row, message)

    def as_dict(self) -> dict:
        return {
            "sheets": {
                name: {"rows": s.rows, "imported": s.imported, "skipped": s.skipped}
                for name, s in self.sheets.items()
            },
            "restored_animals": self.restored_animals,
            "fixes": dict(self.fixes.most_common()),
            "problems": {
                kind: {
                    "count": count,
                    "examples": [
                        {"sheet": p.sheet, "row": p.row, "message": p.message}
                        for p in self.problem_examples[kind]
                    ],
                }
                for kind, count in self.problem_counts.most_common()
            },
            "errors": self.errors,
        }

    def as_text(self) -> str:
        lines = ["Импорт завершён.", "", "Листы:"]
        for name, s in self.sheets.items():
            lines.append(f"  {name:<20} строк {s.rows:>6}  загружено {s.imported:>6}  пропущено {s.skipped:>5}")
        if self.restored_animals:
            lines += ["", f"Восстановлено животных, которых не было в реестре: {self.restored_animals}"]
        if self.fixes:
            lines += ["", "Исправлено автоматически:"]
            lines += [f"  {kind}: {count}" for kind, count in self.fixes.most_common()]
        if self.problem_counts:
            lines += ["", "Требует проверки:"]
            for kind, count in self.problem_counts.most_common():
                lines.append(f"  {kind}: {count}")
                for p in self.problem_examples[kind][:3]:
                    where = f"{p.sheet}, строка {p.row}" if p.row else p.sheet
                    lines.append(f"      — {where}: {p.message}")
        if self.errors:
            lines += ["", "Ошибки:"] + [f"  {e}" for e in self.errors]
        return "\n".join(lines)
