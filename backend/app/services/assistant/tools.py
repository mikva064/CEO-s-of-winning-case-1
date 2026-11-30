"""Инструменты ассистента: что модель может узнать и подготовить.

Модель сама в базу не ходит и ничего не записывает. Она вызывает эти функции,
а они работают с теми же сервисами, что и экраны. Запись — только черновик:
её проверяет человек и сохраняет обычным эндпоинтом журнала (роль, проверки, журнал изменений).
"""

import datetime as dt
import difflib
import inspect
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import schemas
from app.config import settings
from app.i18n import t
from app.models import Animal, AnimalStatus, Bull, HerdGroup, Insemination, Role, Sex, Treatment, User
from app.permissions import WRITE_ROLES
from app.services import breeding, herd, herd_logic, passport
from app.services.completeness import DataWindow, find_issues

MAX_LIST = 15


@dataclass
class Context:
    db: Session
    user: User
    drafts: list[schemas.RecordDraft] = field(default_factory=list)
    animals: dict[int, schemas.AnimalShort] = field(default_factory=dict)

    @property
    def as_of(self) -> dt.date:
        return herd_logic.data_as_of(self.db)

    @property
    def today(self) -> dt.date:
        """Дата записи по умолчанию: закреплённая дата демо или сегодняшний день."""
        return settings.as_of_date or dt.date.today()

    def remember(self, animal: Animal) -> schemas.AnimalShort:
        short = schemas.AnimalShort.model_validate(animal)
        self.animals[animal.id] = short
        return short


class ToolError(Exception):
    """Понятная человеку причина: модель передаст её пользователю."""


# ---------- Поиск животного ----------


def _animal_label(animal: Animal) -> str:
    return f"№ {animal.inv_number}" + (f" «{animal.name}»" if animal.name else "")


def _resolve(ctx: Context, number: Any) -> Animal:
    """Инв. № или ИНЖ. Номер мог принадлежать нескольким животным: берём того, кто сейчас в стаде."""
    text = str(number or "").strip().upper().replace(" ", "")
    if not text:
        raise ToolError(t("assistant.err.need", fields=t("field.inv_number")))
    condition = Animal.inzh == text
    digits = re.sub(r"\D", "", text)
    if digits and digits == text:
        condition = or_(condition, Animal.inv_number == int(digits))
    animal = ctx.db.scalars(
        select(Animal)
        .where(condition)
        .order_by((Animal.status == AnimalStatus.in_herd).desc(), Animal.id.desc())
        .limit(1)
    ).first()
    if animal is None:
        raise ToolError(t("assistant.err.no_animal", number=number))
    return animal


def find_animal(ctx: Context, query: str) -> dict:
    text = (query or "").strip()
    if not text:
        raise ToolError(t("assistant.err.need", fields=t("field.inv_number")))
    conditions = [Animal.inzh.ilike(f"%{text}%"), Animal.name.ilike(f"%{text}%")]
    if text.isdigit():
        conditions.append(Animal.inv_number == int(text))
    found = ctx.db.scalars(
        select(Animal)
        .where(or_(*conditions))
        .order_by((Animal.status == AnimalStatus.in_herd).desc(), Animal.inv_number)
        .limit(8)
    ).all()
    return {
        "found": len(found),
        "animals": [_brief(ctx, a) for a in found],
    }


def _brief(ctx: Context, animal: Animal) -> dict:
    ctx.remember(animal)
    return {
        "inv_number": animal.inv_number,
        "name": animal.name,
        "inzh": animal.inzh,
        "status": animal.status.value,
        "group": animal.group.name if animal.group else None,
        "birth_date": animal.birth_date,
    }


def animal_info(ctx: Context, inv_number: Any) -> dict:
    animal = passport.load_animal(ctx.db, _resolve(ctx, inv_number).id)
    ctx.remember(animal)
    as_of = ctx.as_of
    tests = sorted(animal.milk_tests, key=lambda m: m.date)
    last_test = tests[-1] if tests else None
    lactations = herd_logic.lactations(animal)
    issues = find_issues(animal, as_of, DataWindow.load(ctx.db))
    return {
        "inv_number": animal.inv_number,
        "name": animal.name,
        "inzh": animal.inzh,
        "sex": animal.sex.value,
        "breed": animal.breed,
        "birth_date": animal.birth_date,
        "status": animal.status.value,
        "group": animal.group.name if animal.group else None,
        "mother_inv_number": animal.mother.inv_number if animal.mother else None,
        "father_bull": animal.father.code if animal.father else None,
        "lactation_number": lactations[-1]["number"] if lactations else None,
        "repro_state": herd_logic.repro_state(animal),
        "expected_calving": herd_logic.expected_calving_date(animal),
        "milk_withdrawal_until": herd_logic.active_withdrawal_until(animal, as_of),
        "last_milk_test": (
            {"date": last_test.date, "milk_kg": last_test.milk_kg, "scc_thousand": last_test.scc_thousand}
            if last_test
            else None
        ),
        "problems": [i.message for i in issues],
        "last_events": [
            f"{item.date:%d.%m.%Y} {item.title}" + (f": {item.details}" if item.details else "")
            for item in passport.build_timeline(animal)[:8]
        ],
    }


# ---------- Стадо ----------


def herd_summary(ctx: Context) -> dict:
    summary = herd.summary(ctx.db, ctx.as_of)
    # Ключи по-русски и однозначно: небольшая модель путается в английских кодах
    return {
        "дата_данных": summary.as_of,
        "всего_голов_в_стаде": summary.total_in_herd,
        "голов_по_группам": {g.group_name: g.total for g in summary.by_group},
        "коровы_и_тёлки_по_воспроизводству": {t(f"repro.{k}"): n for k, n in summary.repro.items() if k != "not_applicable"},
        "стельных": summary.repro.get("pregnant", 0),
        "животных_с_неполной_историей": summary.incomplete_animals,
        "проблемы_в_данных": {t(f"issue.{code}"): n for code, n in summary.issues_by_code.items()},
        "коров_под_запретом_сдачи_молока": summary.under_milk_withdrawal,
    }


def upcoming_tasks(ctx: Context, days: Any = 14) -> dict:
    horizon = max(0, min(int(days or 14), 90))
    tasks = herd.tasks(ctx.db, ctx.as_of, horizon)
    by_kind = Counter(task.kind for task in tasks)
    return {
        "as_of": ctx.as_of,
        "days": horizon,
        "total": len(tasks),
        "by_kind": dict(by_kind),
        "overdue": sum(task.overdue for task in tasks),
        "first": [
            f"{task.due_date:%d.%m} № {task.animal.inv_number}: {task.message}" + (" (просрочено)" if task.overdue else "")
            for task in tasks[:MAX_LIST]
        ],
    }


def milk_withdrawal(ctx: Context) -> dict:
    items = herd.milk_withdrawal(ctx.db, ctx.as_of)
    return {
        "as_of": ctx.as_of,
        "total": len(items),
        "cows": [
            f"№ {i.animal.inv_number}{' ' + i.animal.name if i.animal.name else ''}: до {i.until:%d.%m.%Y} "
            f"({i.diagnosis}{', ' + i.drug if i.drug else ''})"
            for i in items[:MAX_LIST]
        ],
    }


def recommend_bull(ctx: Context, inv_number: Any) -> dict:
    animal = _resolve(ctx, inv_number)
    ctx.remember(animal)
    advice = breeding.advice(ctx.db, animal)

    def describe(option: schemas.BullOption) -> str:
        parts = [option.bull.code + (f" {option.bull.name}" if option.bull.name else "")]
        if option.conception_rate_pct is not None:
            parts.append(f"стельность {option.conception_rate_pct}%")
        if option.daughters_avg_milk_kg is not None:
            parts.append(f"удой дочерей {option.daughters_avg_milk_kg} кг")
        if option.relation:
            parts.append(f"{option.relation}, инбридинг {option.inbreeding_pct}%")
        return ", ".join(parts)

    allowed = [o for o in advice.options if o.allowed and not o.beef_bull]
    forbidden = [o for o in advice.options if o.risk == "forbidden"]
    return {
        "animal": _animal_label(animal),
        "message": advice.message,
        "recommended": describe(advice.recommended) if advice.recommended else None,
        "alternatives": [describe(o) for o in allowed[1:4]],
        "forbidden_related": [describe(o) for o in forbidden],
    }


# ---------- Черновики записей ----------

KIND_PERMISSION = {
    "milk_test": "milk_tests",
    "insemination": "inseminations",
    "ultrasound": "inseminations",
    "calving": "calvings",
    "treatment": "treatments",
    "vet_event": "vet_events",
    "movement": "movements",
}
FEMALE_ONLY = {"milk_test", "insemination", "ultrasound", "calving"}


def _parse_date(ctx: Context, value: Any) -> dt.date:
    if value in (None, ""):
        return ctx.today
    text = str(value).strip().lower()
    if text in {"сегодня", "бүгін", "today"}:
        return ctx.today
    if text in {"вчера", "кеше", "yesterday"}:
        return ctx.today - dt.timedelta(days=1)
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ToolError(t("assistant.err.bad_date", value=value))


def _number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    if isinstance(value, int | float):
        return float(value)
    match = re.search(r"-?\d+(?:[.,]\d+)?", str(value))
    return float(match.group().replace(",", ".")) if match else None


def _fmt(value: Any) -> str:
    if isinstance(value, dt.date):
        return f"{value:%d.%m.%Y}"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _check_role(ctx: Context, kind: str) -> None:
    allowed = WRITE_ROLES[KIND_PERMISSION[kind]]
    if ctx.user.role == Role.admin or ctx.user.role in allowed:
        return
    raise ToolError(
        t(
            "assistant.err.role",
            roles=", ".join(t(f"role.{r.value}") for r in sorted(allowed, key=lambda r: r.value)),
            role=t(f"role.{ctx.user.role.value}"),
        )
    )


def _check_animal(animal: Animal, kind: str, date: dt.date) -> None:
    if kind in FEMALE_ONLY and animal.sex != Sex.female:
        raise ToolError(t("err.female_only"))
    if animal.disposal is not None and date > animal.disposal.date:
        raise ToolError(t("err.animal_disposed", date=f"{animal.disposal.date:%d.%m.%Y}"))
    if date > dt.date.today():
        raise ToolError(t("err.date_in_future"))
    if animal.birth_date and date < animal.birth_date:
        raise ToolError(t("err.date_before_birth"))


def _validated(schema: type[BaseModel], payload: dict) -> dict:
    try:
        return schema.model_validate(payload).model_dump(mode="json", exclude_none=True)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise ToolError(problems) from exc


# ---------- Похожие названия: голос слышит «Тейбурилл» вместо «Тайбурыл» ----------

_TRANSLIT = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "",
    "э": "e", "ю": "yu", "я": "ya", "қ": "k", "ғ": "g", "ң": "n", "ү": "u", "ұ": "u", "ө": "o", "ә": "a", "і": "i", "һ": "h",
})


def _norm(text: str) -> str:
    return re.sub(r"[\s\-.,()«»\"']+", "", text.casefold().replace("ё", "е"))


def _closest(heard: str, options: dict[str, object], cutoff: float):
    """Самый похожий вариант, если он достаточно похож и заметно лучше второго (иначе — не угадываем)."""
    variants = {_norm(heard), _norm(heard).translate(_TRANSLIT)}
    scored: dict[int, tuple[float, object]] = {}
    for key, value in options.items():
        score = max(difflib.SequenceMatcher(None, v, key).ratio() for v in variants)
        if score > scored.get(id(value), (0, None))[0]:
            scored[id(value)] = (score, value)
    ranked = sorted(scored.values(), key=lambda x: x[0], reverse=True)
    if not ranked or ranked[0][0] < cutoff:
        return None
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.08:
        return None
    return ranked[0][1]


def _find_bull(ctx: Context, text: str) -> tuple[Bull | None, bool]:
    """→ (бык, найден ли по похожему написанию). Сначала точное совпадение кода или клички, затем похожее."""
    value = text.strip().casefold()
    bulls = ctx.db.scalars(select(Bull)).all()
    for match in (
        lambda b: b.code.casefold() == value,
        lambda b: (b.name or "").casefold() == value,
        lambda b: value in b.code.casefold() or (b.name and value in b.name.casefold()),
    ):
        found = [b for b in bulls if match(b)]
        if found:
            return found[0], False
    options: dict[str, object] = {}
    for bull in bulls:
        options[_norm(bull.code)] = bull
        if bull.name:
            options[_norm(bull.name)] = bull
            options[_norm(bull.name).translate(_TRANSLIT)] = bull
    guess = _closest(text, options, cutoff=0.65)
    return guess, guess is not None


def _known_drugs(ctx: Context) -> list[str]:
    rows = ctx.db.execute(
        select(Treatment.drug, func.count()).where(Treatment.drug.is_not(None)).group_by(Treatment.drug).order_by(func.count().desc())
    ).all()
    return [name for name, _ in rows]


def _canonical_drug(ctx: Context, heard: str) -> tuple[str, bool]:
    """Название препарата как в ветжурнале фермы. → (название, исправлено ли по похожему)."""
    drugs = _known_drugs(ctx)
    exact = next((d for d in drugs if _norm(d) == _norm(heard)), None)
    if exact:
        return exact, False
    # Назвали коротко («флунекс»), а в журнале — «Флунекс + расчистка»: берём, только если вариант один
    containing = [d for d in drugs if len(_norm(heard)) >= 5 and _norm(heard) in _norm(d)]
    if len(containing) == 1:
        return containing[0], True
    guess = _closest(heard, {_norm(d): d for d in drugs}, cutoff=0.8)
    return (guess, True) if guess else (heard, False)


def vocabulary(db: Session) -> list[str]:
    """Клички быков (сначала самые используемые) и препараты фермы — подсказка для распознавания речи."""
    bulls = db.execute(
        select(Bull.name, func.count(Insemination.id))
        .outerjoin(Insemination, Insemination.bull_id == Bull.id)
        .where(Bull.name.is_not(None))
        .group_by(Bull.id)
        .order_by(func.count(Insemination.id).desc())
        .limit(25)
    ).all()
    drugs = db.execute(
        select(Treatment.drug).where(Treatment.drug.is_not(None)).group_by(Treatment.drug).order_by(func.count().desc()).limit(12)
    ).scalars().all()
    return [name for name, _ in bulls] + list(drugs)


def _usual_withdrawal(ctx: Context, drug: str) -> int | None:
    """Самый частый срок ожидания по молоку для этого препарата в ветжурнале фермы."""
    # Сравнение в Python: lower() в SQLite не понимает кириллицу
    wanted = drug.strip().casefold()
    rows = ctx.db.execute(
        select(Treatment.drug, Treatment.milk_withdrawal_days, func.count())
        .where(Treatment.drug.is_not(None), Treatment.milk_withdrawal_days.is_not(None))
        .group_by(Treatment.drug, Treatment.milk_withdrawal_days)
    ).all()
    counts = Counter()
    for name, days, n in rows:
        if name.strip().casefold() == wanted:
            counts[days] += n
    if not counts:
        return None
    # Самый частый срок; при равенстве — больший (безопаснее для молока)
    return max(counts, key=lambda days: (counts[days], days))


def _guess_kind(data: dict) -> str | None:
    """Модель иногда не указывает вид записи — определяем по тому, какие данные она передала."""
    result = str(data.get("result") or "").casefold()
    if data.get("diagnosis") or data.get("drug"):
        return "treatment"
    if data.get("milk_kg") is not None or data.get("scc_thousand") is not None:
        return "milk_test"
    if data.get("bull"):
        return "insemination"
    if result.startswith(("стел", "ялов", "буаз", "қысыр")):
        return "ultrasound"
    if data.get("calf_sex") or data.get("calf_weight_kg") is not None:
        return "calving"
    if data.get("group"):
        return "movement"
    if data.get("event"):
        return "vet_event"
    return None


def draft_record(ctx: Context, inv_number: Any, kind: str | None = None, date: Any = None, **data: Any) -> dict:
    kind = kind or _guess_kind(data)
    if kind not in KIND_PERMISSION:
        raise ToolError(t("assistant.err.unknown_kind", kind=kind or "?"))
    _check_role(ctx, kind)
    animal = passport.load_animal(ctx.db, _resolve(ctx, inv_number).id)
    when = _parse_date(ctx, date)
    _check_animal(animal, kind, when)

    fields = [(t("assistant.f.animal"), _animal_label(animal)), (t("assistant.f.date"), when)]
    warnings: list[str] = []
    method, endpoint = "POST", ""
    base = {"animal_id": animal.id, "date": when.isoformat()}

    if kind == "milk_test":
        values = {k: _number(data.get(k)) for k in ("milk_kg", "fat_pct", "protein_pct", "scc_thousand")}
        if values["milk_kg"] is None and values["scc_thousand"] is None:
            raise ToolError(t("assistant.err.need", fields=t("assistant.f.milk")))
        payload = _validated(schemas.MilkTestIn, {**base, **values})
        endpoint = "/api/milk-tests"
        for key, label in (("milk_kg", "milk"), ("fat_pct", "fat"), ("protein_pct", "protein"), ("scc_thousand", "scc")):
            if values[key] is not None:
                fields.append((t(f"assistant.f.{label}"), values[key]))
        if values["milk_kg"] == 0:
            warnings.append(t("assistant.warn.milk_zero"))

    elif kind == "insemination":
        bull_text = str(data.get("bull") or "").strip()
        if not bull_text:
            raise ToolError(t("assistant.err.need", fields=t("assistant.f.bull")))
        bull, guessed = _find_bull(ctx, bull_text)
        payload = {**base, "bull_id": bull.id} if bull else {**base, "bull_raw": bull_text}
        payload = _validated(schemas.InseminationCreate, payload)
        endpoint = "/api/inseminations"
        fields.append((t("assistant.f.bull"), f"{bull.code}{' ' + bull.name if bull.name else ''}" if bull else bull_text))
        if bull is None:
            warnings.append(t("assistant.warn.bull_unknown", bull=bull_text))
        elif guessed:
            warnings.append(t("assistant.warn.bull_guess", heard=bull_text, bull=bull.name or bull.code))
        else:
            related = breeding.related_bull(ctx.db, animal, bull.id)
            if related is not None:
                warnings.append(
                    t("assistant.warn.related_bull", relation=related.relation or "?", pct=related.inbreeding_pct)
                )

    elif kind == "ultrasound":
        result = str(data.get("result") or "").strip().lower()
        if result.startswith(("стел", "буаз", "preg", "+", "да")):
            value = "pregnant"
        elif result.startswith(("ялов", "нестел", "не стел", "қысыр", "open", "-", "нет")):
            value = "open"
        else:
            raise ToolError(t("assistant.err.need", fields=t("assistant.f.result")))
        candidates = sorted((i for i in animal.inseminations if i.date <= when), key=lambda i: i.date)
        if not candidates:
            raise ToolError(t("assistant.err.no_insemination"))
        insemination = candidates[-1]
        method, endpoint = "PATCH", f"/api/inseminations/{insemination.id}"
        payload = {"ultrasound_date": when.isoformat(), "ultrasound_result": value}
        fields.append((t("tl.insemination"), insemination.date))
        fields.append((t("assistant.f.result"), t(f"us.{value}")))

    elif kind == "calving":
        sex = str(data.get("calf_sex") or "").strip().lower()
        calf_sex = "female" if sex.startswith(("тел", "f", "ж", "қаш", "ұрғ")) else "male" if sex.startswith(("бы", "m", "му", "ер", "бұқ")) else None
        weight = _number(data.get("calf_weight_kg"))
        payload = _validated(
            schemas.CalvingIn,
            {**base, "calf_sex": calf_sex, "calf_weight_kg": weight, "note": data.get("note") or None},
        )
        endpoint = "/api/calvings"
        if calf_sex:
            fields.append((t("assistant.f.calf_sex"), t(f"sex.{calf_sex}")))
        if weight is not None:
            fields.append((t("assistant.f.calf_weight"), weight))

    elif kind == "treatment":
        diagnosis = str(data.get("diagnosis") or "").strip()
        if not diagnosis and data.get("drug"):
            # «1914, мастит, лечим …» — модель иногда кладёт диагноз в примечание
            diagnosis = str(data.get("note") or "").strip()
            data = {**data, "note": None}
        if not diagnosis:
            raise ToolError(t("assistant.err.need", fields=t("assistant.f.diagnosis")))
        drug = str(data.get("drug") or "").strip() or None
        if drug:
            heard_drug = drug
            drug, guessed_drug = _canonical_drug(ctx, drug)
            if guessed_drug:
                warnings.append(t("assistant.warn.drug_guess", heard=heard_drug, drug=drug))
        course = _number(data.get("course_days"))
        withdrawal = _number(data.get("milk_withdrawal_days"))
        if withdrawal is None and drug:
            usual = _usual_withdrawal(ctx, drug)
            if usual is not None:
                withdrawal = float(usual)
                warnings.append(t("assistant.warn.withdrawal_from_history", days=usual, drug=drug))
        if withdrawal is None and animal.sex == Sex.female:
            warnings.append(t("assistant.warn.no_withdrawal"))
        payload = _validated(
            schemas.TreatmentIn,
            {
                **base,
                "diagnosis": diagnosis,
                "drug": drug,
                "course_days": int(course) if course else None,
                "milk_withdrawal_days": int(withdrawal) if withdrawal is not None else None,
                "veterinarian": ctx.user.full_name,
            },
        )
        endpoint = "/api/treatments"
        fields.append((t("assistant.f.diagnosis"), diagnosis))
        for label, value in (("drug", drug), ("course", course), ("withdrawal", withdrawal)):
            if value is not None:
                fields.append((t(f"assistant.f.{label}"), value))

    elif kind == "vet_event":
        event = str(data.get("event") or "").strip()
        if not event:
            raise ToolError(t("assistant.err.need", fields=t("assistant.f.event")))
        result = str(data.get("result") or "").strip() or None
        payload = _validated(
            schemas.VetEventIn, {**base, "event": event, "result": result, "performed_by": ctx.user.full_name}
        )
        endpoint = "/api/vet-events"
        fields.append((t("assistant.f.event"), event))
        if result:
            fields.append((t("assistant.f.result"), result))

    else:  # movement
        name = str(data.get("group") or "").strip()
        groups = ctx.db.scalars(select(HerdGroup).order_by(HerdGroup.name)).all()
        group = next((g for g in groups if g.name.lower() == name.lower()), None) or next(
            (g for g in groups if name and name.lower() in g.name.lower()), None
        )
        if group is None:
            raise ToolError(t("assistant.err.no_group", name=name, groups=", ".join(g.name for g in groups)))
        payload = _validated(schemas.MovementIn, {**base, "to_group_id": group.id})
        endpoint = "/api/movements"
        fields.append((t("assistant.f.group"), group.name))

    draft = schemas.RecordDraft(
        kind=kind,
        title=t(f"assistant.kind.{kind}"),
        method=method,
        endpoint=endpoint,
        payload=payload,
        animal=ctx.remember(animal),
        fields=[schemas.DraftField(label=label, value=_fmt(value)) for label, value in fields],
        warnings=warnings,
    )
    ctx.drafts.append(draft)
    return {
        "draft_ready": True,
        "saved": False,
        "note": "Черновик показан пользователю. Он проверит его и нажмёт «Сохранить». Сам ты ничего не сохранил.",
        "title": draft.title,
        "fields": {f.label: f.value for f in draft.fields},
        "warnings": warnings,
    }


# ---------- Описание для модели ----------

_STR = {"type": "string"}
_NUM = {"type": "number"}
_INV = {"type": "string", "description": "Инвентарный номер животного (например 1001) или ИНЖ"}

TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "find_animal",
            "description": "Найти животное по инвентарному номеру, ИНЖ или кличке",
            "parameters": {"type": "object", "properties": {"query": _STR}, "required": ["query"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "animal_info",
            "description": "Паспорт животного: группа, лактация, стельность, ожидаемый отёл, последняя дойка, "
            "запрет сдачи молока, проблемы в истории, последние события",
            "parameters": {"type": "object", "properties": {"inv_number": _INV}, "required": ["inv_number"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "herd_summary",
            "description": "Сводка по стаду: головы по группам, стельные и яловые, неполные истории, проблемы",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "upcoming_tasks",
            "description": "Задачи на ближайшие дни: УЗИ на стельность, запуск в сухостой, ожидаемые отёлы",
            "parameters": {"type": "object", "properties": {"days": {"type": "integer"}}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "milk_withdrawal",
            "description": "Коровы, молоко которых нельзя сдавать в общий танк (срок ожидания после лечения)",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recommend_bull",
            "description": "Подобрать быка для осеменения коровы без близкородственного спаривания",
            "parameters": {"type": "object", "properties": {"inv_number": _INV}, "required": ["inv_number"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_record",
            "description": "Подготовить черновик записи в журнал по словам пользователя. НЕ сохраняет: "
            "пользователь сам проверит и нажмёт «Сохранить». Передавай только то, что пользователь сказал.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": list(KIND_PERMISSION),
                        "description": "milk_test — контрольная дойка; insemination — осеменение; ultrasound — "
                        "УЗИ на стельность; calving — отёл; treatment — лечение; vet_event — вакцинация, "
                        "обработка или исследование; movement — перевод в другую группу",
                    },
                    "inv_number": _INV,
                    "date": {"type": "string", "description": "Дата ГГГГ-ММ-ДД. Не указана — сегодня"},
                    "milk_kg": {**_NUM, "description": "Суточный удой, кг (литры считай килограммами)"},
                    "fat_pct": _NUM,
                    "protein_pct": _NUM,
                    "scc_thousand": {**_NUM, "description": "Соматические клетки, тыс./мл"},
                    "bull": {"type": "string", "description": "Код или кличка быка"},
                    "result": {"type": "string", "description": "УЗИ: стельная / яловая; исследование: результат"},
                    "calf_sex": {"type": "string", "description": "тёлочка или бычок"},
                    "calf_weight_kg": _NUM,
                    "diagnosis": _STR,
                    "drug": _STR,
                    "course_days": {"type": "integer"},
                    "milk_withdrawal_days": {"type": "integer"},
                    "event": {"type": "string", "description": "Название мероприятия: вакцинация против ящура и т. п."},
                    "group": {"type": "string", "description": "Название группы для перевода"},
                    "note": _STR,
                },
                "required": ["kind", "inv_number"],
            },
        },
    },
]

HANDLERS: dict[str, Callable[..., dict]] = {
    "find_animal": find_animal,
    "animal_info": animal_info,
    "herd_summary": herd_summary,
    "upcoming_tasks": upcoming_tasks,
    "milk_withdrawal": milk_withdrawal,
    "recommend_bull": recommend_bull,
    "draft_record": draft_record,
}


def execute(ctx: Context, name: str, arguments: dict) -> dict:
    handler = HANDLERS.get(name)
    if handler is None:
        return {"error": f"Нет такого инструмента: {name}"}
    clean = {k: v for k, v in (arguments or {}).items() if v not in (None, "")}
    params = inspect.signature(handler).parameters
    if not any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        clean = {k: v for k, v in clean.items() if k in params}  # лишние аргументы модели отбрасываем
    try:
        return handler(ctx, **clean)
    except ToolError as exc:
        result = {"error": str(exc)}
        if name == "draft_record":
            result["draft_ready"] = False
            result["note"] = "Черновик НЕ создан. Объясни пользователю причину."
        return result
    except TypeError as exc:  # не хватает обязательного аргумента
        return {"error": f"Неверные аргументы: {exc}"}
