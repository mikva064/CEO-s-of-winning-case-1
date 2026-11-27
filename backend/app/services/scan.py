"""Поиск животного по тексту, распознанному с бирки камерой телефона.

Распознавание с грязной, гнутой бирки ошибается предсказуемо: путает O и 0,
I и 1, B и 8, теряет буквы «KZT» или часть цифр. Поэтому мы не открываем
одно животное «на удачу», а возвращаем до нескольких кандидатов с оценкой
уверенности — человек выбирает своего одним касанием.

Порядок проверок:
  1. полный ИНЖ (9 цифр после KZT) — точное совпадение;
  2. короткое число — инвентарный номер (ошейник, система доения);
  3. хвост ИНЖ — на бирке крупно напечатаны последние цифры;
  4. ИНЖ с одной ошибочной/лишней/потерянной цифрой.
"""

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Animal, AnimalStatus
from app.services import passport_token

# Что распознавание путает с цифрами
_CONFUSABLE = str.maketrans({
    "O": "0", "О": "0", "D": "0", "Q": "0", "U": "0",
    "I": "1", "L": "1", "|": "1", "!": "1", "J": "1",
    "Z": "2", "З": "3",
    "A": "4", "Ч": "4",
    "S": "5",
    "G": "6", "Б": "6",
    "T": "7",
    "B": "8", "В": "8",
    "g": "9", "q": "9",
})

# Префикс ИНЖ «KZT», в том числе прочитанный с ошибками (K2T, KZ7, КЗТ…)
_PREFIX = re.compile(r"^(?:[KКXХ][ZЗ2][TТ7]|[KКXХ]?[ZЗ]?[TТ])")

INZH_DIGITS = 9
MAX_INV_DIGITS = 5
MIN_SUFFIX_DIGITS = 4


@dataclass(frozen=True)
class Match:
    animal: Animal
    kind: str  # passport_qr | inzh_exact | inv_number | inzh_suffix | inzh_fuzzy
    confidence: float


def _token_digits(token: str) -> tuple[str, bool]:
    """Один кусок текста → цифры, с исправлением похожих символов."""
    # «g» и «q» в нижнем регистре похожи на 9, в верхнем — нет, поэтому их не поднимаем
    upper = "".join(ch if ch in "gq" else ch.upper() for ch in token)
    upper = _PREFIX.sub("", upper, count=1)
    converted = upper.translate(_CONFUSABLE)
    digits = re.sub(r"\D", "", converted)
    return digits, digits != re.sub(r"\D", "", upper)


def digit_runs(text: str) -> tuple[list[str], bool]:
    """Числа-кандидаты из распознанного текста → (числа, исправлялись ли символы).

    Камера часто разбивает номер на куски («KZT 1465 0951 0») или захватывает
    лишнее (год, название). Поэтому пробуем каждый кусок и склейки соседних.
    """
    tokens = [t for t in re.split(r"[\s\-_.,:;/\\]+", text.strip()) if t]
    runs: set[str] = set()
    corrected = False
    for start in range(len(tokens)):
        for end in range(start + 1, len(tokens) + 1):
            digits, fixed = _token_digits("".join(tokens[start:end]))
            if not digits or len(digits) > INZH_DIGITS + 1:
                continue
            runs.add(digits)
            corrected = corrected or fixed
    return sorted(runs, key=len, reverse=True), corrected


def _within_one_edit(a: str, b: str) -> bool:
    """Строки отличаются не более чем одной заменой, вставкой или удалением."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1 :] == short for i in range(len(long_)))


def find_candidates(db: Session, text: str, limit: int = 3) -> tuple[list[Match], list[str]]:
    # QR-код с распечатанного паспорта: подписанная ссылка однозначно указывает на животное
    token = passport_token.find_in_text(text)
    if token is not None:
        animal = db.get(Animal, token.animal_id)
        if animal is not None:
            return [Match(animal, "passport_qr", 1.0)], []

    runs, corrected = digit_runs(text)
    found: dict[int, Match] = {}

    def add(animal: Animal, kind: str, confidence: float) -> None:
        if corrected:
            confidence -= 0.05
        current = found.get(animal.id)
        if current is None or current.confidence < confidence:
            found[animal.id] = Match(animal, kind, round(confidence, 2))

    all_inzh: list[tuple[str, Animal]] | None = None

    for run in runs:
        if len(run) == INZH_DIGITS:
            exact = db.scalars(select(Animal).where(Animal.inzh == f"KZT{run}")).first()
            if exact:
                add(exact, "inzh_exact", 1.0)
                continue

        if len(run) <= MAX_INV_DIGITS:
            for animal in db.scalars(select(Animal).where(Animal.inv_number == int(run))):
                add(animal, "inv_number", 0.9)

        if MIN_SUFFIX_DIGITS <= len(run) < INZH_DIGITS:
            suffix_hits = db.scalars(
                select(Animal).where(Animal.inzh.like(f"%{run}")).limit(20)
            ).all()
            for animal in suffix_hits:
                # чем больше цифр совпало и чем меньше похожих, тем увереннее
                add(animal, "inzh_suffix", 0.5 + 0.05 * len(run) - 0.05 * (len(suffix_hits) - 1))

        if INZH_DIGITS - 1 <= len(run) <= INZH_DIGITS + 1:
            if all_inzh is None:
                all_inzh = [(a.inzh[3:], a) for a in db.scalars(select(Animal).where(Animal.inzh.is_not(None)))]
            for digits, animal in all_inzh:
                if digits != run and _within_one_edit(digits, run):
                    add(animal, "inzh_fuzzy", 0.6)

    # Сначала животные в стаде: бирку сканируют у живой коровы
    ranked = sorted(
        found.values(),
        key=lambda m: (m.animal.status == AnimalStatus.in_herd, m.confidence),
        reverse=True,
    )
    return ranked[:limit], runs
