"""
ТОЛЬКО ДЛЯ АВТОНОМНОГО ДЕМО-РЕЖИМА ФРОНТЕНДА (без сервера, на случай, если на защите не поднимется бэкенд).
Эталонный импорт в базу — backend/app/importer (python -m app.importer); в пилоте используется он.

Импорт «Кейс 1. Набор данных.xlsx» → нормализованный JSON для фронтенда (мок-API).

Запуск:  python scripts/import_excel.py "../Кейс 1. Набор данных.xlsx"
Результат: public/data/animals.json, public/data/herd.json, public/data/a/<id>.json

Что чинит:
  * даты в трёх форматах (datetime, 'дд.мм.гггг', 'дд.мм.гг', 'гггг-мм-дд');
  * ИНЖ: 'KZ T1 98581599', 'kzt…', 'T…' → 'KZT#########';
  * повторно используемые инв. № — событие привязывается к животному,
    которое носило этот номер на дату события;
  * ветжурнал: животное указано то номером, то кличкой, то '1034 Liesl';
  * породы, группы, статусы, пол телёнка, быки, результаты исследований — к справочникам.
Также считает предупреждения (пропуски/противоречия) и сводку по стаду.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import openpyxl

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "public" / "data"
TODAY = date(2026, 10, 31)  # данные заканчиваются 10.2026 — «сегодня» для демо

# ---------------------------------------------------------------- справочники
GROUPS = {
    "дойная гр. 1": "Дойное 1", "дойн.1": "Дойное 1", "дойное 1": "Дойное 1",
    "дойная гр. 2": "Дойное 2", "дойное 2": "Дойное 2",
    "сухостойные": "Сухостой", "сухостой": "Сухостой",
    "тёлки 6-12 мес.": "Тёлки 6–12 мес", "телки 6-12 мес": "Тёлки 6–12 мес",
    "телки 3-6 мес": "Тёлки 3–6 мес",
    "телки случного возраста": "Тёлки случного возраста",
    "телята до 3 мес": "Телята до 3 мес",
    "профилакторий": "Профилакторий", "нетели": "Нетели", "новотельные": "Новотельные",
    "раздой": "Раздой", "родильное": "Родильное", "госпиталь": "Госпиталь", "карантин": "Карантин",
}
CATEGORY = {
    "Профилакторий": "Телята", "Телята до 3 мес": "Телята",
    "Тёлки 3–6 мес": "Ремонтные тёлки", "Тёлки 6–12 мес": "Ремонтные тёлки",
    "Тёлки случного возраста": "Ремонтные тёлки",
    "Нетели": "Нетели и сухостойные", "Сухостой": "Нетели и сухостойные", "Родильное": "Нетели и сухостойные",
    "Новотельные": "Дойные коровы", "Раздой": "Дойные коровы", "Дойное 1": "Дойные коровы", "Дойное 2": "Дойные коровы",
    "Госпиталь": "Госпиталь", "Карантин": "Карантин",
}
GROUP_ORDER = ["Профилакторий", "Телята до 3 мес", "Тёлки 3–6 мес", "Тёлки 6–12 мес", "Тёлки случного возраста",
               "Нетели", "Сухостой", "Родильное", "Новотельные", "Раздой", "Дойное 1", "Дойное 2",
               "Госпиталь", "Карантин"]
MILKING_GROUPS = {"Новотельные", "Раздой", "Дойное 1", "Дойное 2"}


def norm_breed(s):
    if not s:
        return None
    t = str(s).lower()
    if "ангус" in t or "помесь" in t:
        return "Помесь ангус × голштинская"
    if t.startswith("голшт"):
        return "Голштинская"
    if t.startswith("ч") and ("п" in t):
        return "Чёрно-пёстрая"
    return str(s)


def norm_group(s):
    if not s:
        return None
    return GROUPS.get(str(s).strip().lower(), str(s).strip())


def norm_calf_sex(s):
    if not s:
        return None
    return "тёлочка" if str(s).lower().startswith("т") else "бычок"


def norm_result(s):
    if s is None:
        return None
    t = str(s).strip().lower()
    if t in ("отр.", "отр", "-", "отрицательно"):
        return "отрицательно"
    if t.startswith("пол"):
        return "положительно"
    return str(s)


def parse_date(v):
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


INZH_RE = re.compile(r"^KZT\d{9}$")


def norm_inzh(v):
    """→ (нормализованный или None, был_ли_исправлен)"""
    if v is None:
        return None, False
    raw = str(v)
    s = re.sub(r"\s+", "", raw).upper()
    if s.startswith("T") and s[1:].isdigit():
        s = "KZ" + s
    ok = bool(INZH_RE.match(s))
    return (s if ok else None), (s != raw)


def iso(d):
    return d.isoformat() if d else None


# ---------------------------------------------------------------- загрузка
def load(path):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)

    def rows(name, width=16):
        out = []
        for r in wb[name].iter_rows(min_row=2, values_only=True):
            if any(v is not None for v in r):
                out.append(tuple(r) + (None,) * (width - len(r)))
        return out

    return {n: rows(n) for n in ["Реестр", "Осеменения", "Отёлы", "Контрольные дойки", "Ветжурнал",
                                  "Ветмероприятия", "Перемещения", "Выбытие", "Быки"]}


def main(xlsx):
    S = load(xlsx)
    report = []  # отчёт об импорте: лист → строки, привязано, исправлено, не привязано

    # ---------------- быки
    bulls = {}
    for code, nick, breed, supplier, country, *_ in S["Быки"]:
        if code:
            bulls[code.upper()] = {"code": code, "name": nick, "breed": breed, "supplier": supplier, "country": country}
    bull_by_name = {b["name"].upper(): b for b in bulls.values()}

    def parse_bull(s):
        if not s:
            return None
        t = str(s).upper()
        for code, b in bulls.items():
            if code in t:
                return b
        for nm, b in bull_by_name.items():
            if nm in t:
                return b
        return {"code": None, "name": str(s), "breed": None, "supplier": None, "country": None}

    # ---------------- реестр
    animals = []
    fixes = Counter()
    for i, r in enumerate(S["Реестр"]):
        inv, inzh_raw, name, sex, breed, birth, mother, father, origin, country_no, arrival, group, status, note = r[:14]
        inzh, dirty = norm_inzh(inzh_raw)
        if dirty and inzh:
            fixes["ИНЖ приведён к формату"] += 1
        b = parse_date(birth)
        if isinstance(birth, str):
            fixes["дата из текста"] += 1
        nb = norm_breed(breed)
        if breed and nb != breed:
            fixes["порода → справочник"] += 1
        animals.append({
            "_row": i + 2,
            "inv": int(inv) if inv is not None else None,
            "inzh": inzh,
            "inzhRaw": str(inzh_raw) if (inzh_raw is not None and str(inzh_raw) != inzh) else None,
            "name": name,
            "sex": "female" if sex and str(sex).startswith("тёл") else "male",
            "breed": nb,
            "birth": b,
            "_mother": mother, "_father": father,
            "origin": origin,
            "originCountryNo": country_no,
            "arrival": parse_date(arrival),
            "registryGroup": norm_group(group),
            "registryStatus": status,
            "note": note,
            "departure": None,
            "events": [],
            "warnings": [],
        })

    # ID: ИНЖ, если он уникален, иначе ИНЖ/строка
    inzh_count = Counter(a["inzh"] for a in animals if a["inzh"])
    for a in animals:
        if a["inzh"] and inzh_count[a["inzh"]] == 1:
            a["id"] = a["inzh"]
        else:
            a["id"] = f"{a['inzh'] or 'NOINZH'}-R{a['_row']}"
    by_inzh = defaultdict(list)
    by_inv = defaultdict(list)
    for a in animals:
        if a["inzh"]:
            by_inzh[a["inzh"]].append(a)
        if a["inv"] is not None:
            by_inv[a["inv"]].append(a)
    # телята из журнала отёлов, которых нет в реестре (бычки, проданные на откорм)
    restored = 0
    for d_raw, cow_inv, lact, course, sex, weight, calf_inv, note, *_ in S["Отёлы"]:
        d = parse_date(d_raw)
        if calf_inv is None or d is None:
            continue
        ci = int(calf_inv)
        if any(x["birth"] and abs((x["birth"] - d).days) <= 3 for x in by_inv.get(ci, [])):
            continue
        restored += 1
        a = {"_row": None, "id": f"CALF-{ci}-{d.isoformat()}", "inv": ci, "inzh": None, "inzhRaw": None,
             "name": None, "sex": "female" if norm_calf_sex(sex) == "тёлочка" else "male",
             "breed": None, "birth": d, "_mother": None, "_father": None,
             "origin": "собственного воспроизводства", "originCountryNo": None, "arrival": None,
             "registryGroup": None, "registryStatus": None, "note": None, "departure": None,
             "events": [], "warnings": [], "restored": True, "_motherInv": cow_inv}
        animals.append(a)
        by_inv[ci].append(a)
    fixes["восстановлено из журнала отёлов (нет в реестре)"] = restored
    report.append({"sheet": "Реестр", "rows": len(S["Реестр"]), "linked": len(S["Реестр"]), "unlinked": 0,
                   "fixed": sum(fixes.values()), "notes": dict(fixes)})

    def alive_at(a, d, slack=3):
        start = a["birth"] or a["arrival"] or date(1900, 1, 1)
        if d < start - timedelta(days=slack):
            return False
        dep = a["departure"]["_date"] if a["departure"] else None
        return dep is None or d <= dep + timedelta(days=slack)

    def by_inv_at(inv, d):
        if inv is None:
            return None
        try:
            inv = int(float(inv))
        except (TypeError, ValueError):
            return None
        cands = by_inv.get(inv, [])
        if len(cands) <= 1 or d is None:
            return cands[0] if cands else None
        ok = [a for a in cands if alive_at(a, d)]
        if ok:
            return max(ok, key=lambda a: a["birth"] or date.min)
        # ближайший по датам жизни
        return min(cands, key=lambda a: abs(((a["birth"] or d) - d).days))

    def by_inzh_at(v, d):
        z, _ = norm_inzh(v)
        if not z:
            return None
        c = by_inzh.get(z, [])
        if len(c) <= 1 or d is None:
            return c[0] if c else None
        ok = [a for a in c if alive_at(a, d)]
        return (ok or c)[-1]

    ev_seq = [0]

    def add_event(a, d, typ, title, author=None, role=None, source=None, **details):
        ev_seq[0] += 1
        e = {"id": f"e{ev_seq[0]}", "date": iso(d), "type": typ, "title": title,
             "author": author, "role": role, "source": source}
        e.update({k: v for k, v in details.items() if v is not None})
        a["events"].append(e)
        return e

    # ---------------- выбытие (сначала: оно задаёт конец жизни для привязки по инв. №)
    st = Counter()
    disposals = []
    for d_raw, inzh_raw, inv, kind, reason, weight, act, *_ in S["Выбытие"]:
        d = parse_date(d_raw)
        a = None
        z, dirty = norm_inzh(inzh_raw)
        if z and len(by_inzh.get(z, [])) == 1:
            a = by_inzh[z][0]
        if a is None:
            a = by_inv_at(inv, d)
            st["по инв. № и дате"] += 1
            if a is not None and a.get("restored") and z and not a["inzh"]:
                a["inzh"] = z  # ИНЖ телёнка известен только из акта выбытия
                by_inzh[z].append(a)
                st["ИНЖ телёнка взят из акта выбытия"] += 1
        if dirty:
            st["ИНЖ приведён к формату"] += 1
        if a is None:
            st["не привязано"] += 1
            continue
        a["departure"] = {"_date": d, "date": iso(d), "kind": kind, "reason": reason,
                          "weight": weight, "act": act}
        add_event(a, d, "disposal", f"Выбытие: {kind}", source="Выбытие (бухгалтерия)",
                  reason=reason, weight=weight, act=act, kind=kind)
        disposals.append((d, kind, reason))
    report.append({"sheet": "Выбытие", "rows": len(S["Выбытие"]), "linked": len(S["Выбытие"]) - st["не привязано"],
                   "unlinked": st["не привязано"], "fixed": st["ИНЖ приведён к формату"], "notes": dict(st)})

    # ---------------- происхождение
    st = Counter()
    for a in animals:
        m = a.pop("_mother")
        f = a.pop("_father")
        mother = None
        if a.get("_motherInv") is not None:
            mother = by_inv_at(a.pop("_motherInv"), a["birth"])
        elif isinstance(m, str):
            mother = by_inzh_at(m, a["birth"])
            st["мать по ИНЖ"] += 1
        elif m is not None:
            mother = by_inv_at(m, a["birth"])
            st["мать по инв. № на дату рождения"] += 1
        a["mother"] = ({"id": mother["id"], "inv": mother["inv"], "inzh": mother["inzh"], "name": mother["name"]}
                       if mother else None)
        bull = parse_bull(f)
        a["father"] = bull
        if f and bull and bull.get("code") and str(f) != f"{bull['name']} {bull['code']}":
            st["отец → справочник быков"] += 1
        # рождение / поступление
        if a["birth"]:
            add_event(a, a["birth"], "birth", "Рождение",
                      source="Реестр", origin=a["origin"],
                      motherInv=a["mother"]["inv"] if a["mother"] else None,
                      fatherName=bull["name"] if bull else None)
        if a["arrival"]:
            add_event(a, a["arrival"], "arrival", "Поступление на комплекс", source="Реестр",
                      origin=a["origin"], countryNo=a["originCountryNo"])

    # ---------------- осеменения
    st = Counter()
    unl = 0
    for d_raw, inv, bull_raw, sexed, tech, how, uzi_raw, uzi_res, *_ in S["Осеменения"]:
        d = parse_date(d_raw)
        if isinstance(d_raw, str):
            st["дата из текста"] += 1
        a = by_inv_at(inv, d)
        if not a:
            unl += 1
            continue
        bull = parse_bull(bull_raw)
        if bull and bull_raw != (f"{bull['name']} {bull['code']}"):
            st["бык → справочник"] += 1
        add_event(a, d, "insemination", "Осеменение", author=tech, role="техник-осеменатор",
                  source="Журнал осеменений",
                  bull=bull["name"] if bull else None, bullCode=bull["code"] if bull else None,
                  sexed=bool(sexed), method=how, uziDate=iso(parse_date(uzi_raw)), uziResult=uzi_res)
    report.append({"sheet": "Осеменения", "rows": len(S["Осеменения"]), "linked": len(S["Осеменения"]) - unl,
                   "unlinked": unl, "fixed": sum(st.values()), "notes": dict(st)})

    # ---------------- отёлы
    st = Counter()
    unl = 0
    for d_raw, inv, lact, course, sex, weight, calf_inv, note, *_ in S["Отёлы"]:
        d = parse_date(d_raw)
        a = by_inv_at(inv, d)
        if not a:
            unl += 1
            continue
        if sex in ("т", "б"):
            st["пол телёнка → полное слово"] += 1
        calf = by_inv_at(calf_inv, d) if calf_inv is not None else None
        if calf is not None and calf.get("restored") and not calf.get("father"):
            # отец восстановленного телёнка — бык из последнего осеменения матери перед отёлом
            prev = [e for e in a["events"] if e["type"] == "insemination" and e["date"] < iso(d)]
            if prev and prev[-1].get("bull"):
                calf["father"] = bulls.get((prev[-1].get("bullCode") or "").upper()) or {"code": None, "name": prev[-1]["bull"]}
                for e in calf["events"]:
                    if e["type"] == "birth":
                        e["fatherName"] = calf["father"]["name"]
                st["отец телёнка — по осеменению матери"] += 1
        add_event(a, d, "calving", f"Отёл, {norm_calf_sex(sex) or 'пол не указан'}"
                  + (f" {int(weight)} кг" if weight else ""),
                  source="Журнал отёлов (родильное)", role="оператор",
                  lactation=int(lact) if lact is not None else None, course=course,
                  calfSex=norm_calf_sex(sex), calfWeight=weight,
                  calfInv=int(calf_inv) if calf_inv is not None else None,
                  calfId=calf["id"] if calf else None, note=note)
    report.append({"sheet": "Отёлы", "rows": len(S["Отёлы"]), "linked": len(S["Отёлы"]) - unl,
                   "unlinked": unl, "fixed": sum(st.values()), "notes": dict(st)})

    # ---------------- контрольные дойки
    unl = 0
    comma = 0
    for inv, d_raw, milk, fat, prot, scc, dim, *_ in S["Контрольные дойки"]:
        d = parse_date(d_raw)
        a = by_inv_at(inv, d)
        if not a:
            unl += 1
            continue
        if isinstance(milk, str):
            milk = float(milk.replace(",", "."))
            comma += 1
        add_event(a, d, "milk", f"Контрольная дойка: {milk} кг", source="Система доения + лаборатория",
                  role="оператор", milk=milk, fat=fat, protein=prot, scc=scc, dim=dim)
    report.append({"sheet": "Контрольные дойки", "rows": len(S["Контрольные дойки"]),
                   "linked": len(S["Контрольные дойки"]) - unl, "unlinked": unl, "fixed": comma,
                   "notes": {"удой текстом с запятой → число": comma,
                             "английские заголовки → единая модель": len(S["Контрольные дойки"])}})

    # ---------------- ветжурнал
    st = Counter()
    unl = 0
    unresolved = []
    names_index = defaultdict(list)
    for a in animals:
        if a["name"]:
            names_index[a["name"].lower()].append(a)
    for d_raw, who, diag, drug, dose, route, course, wait, vet, *_ in S["Ветжурнал"]:
        d = parse_date(d_raw)
        a = None
        if isinstance(who, (int, float)):
            a = by_inv_at(who, d)
        elif isinstance(who, str):
            m = re.match(r"^\s*(\d+)\s*(.*)$", who)
            if m:
                a = by_inv_at(m.group(1), d)
                st["«номер + кличка» → номер"] += 1
            else:
                c = [x for x in names_index.get(who.strip().lower(), []) if d and alive_at(x, d, 0)]
                # кличка неуникальна: берём, только если однозначно
                if len(c) == 1:
                    a = c[0]
                    st["кличка → животное (однозначно)"] += 1
                else:
                    st[f"кличка неоднозначна ({len(c)} кандидатов)"] += 1
                    if len(unresolved) < 200:
                        unresolved.append({"sheet": "Ветжурнал", "date": iso(d), "animal": who, "what": diag,
                                           "author": vet, "candidates": [
                                               {"id": x["id"], "inv": x["inv"], "group": x["registryGroup"]} for x in c]})
        if not a:
            unl += 1
            continue
        course_d = int(course or 0)
        wait_d = int(wait or 0)
        withdraw = d + timedelta(days=course_d + wait_d) if wait_d > 0 else None
        add_event(a, d, "treatment", diag, author=vet, role="ветврач", source="Ветжурнал",
                  diagnosis=diag, drug=drug, dose=dose, route=route, courseDays=course_d,
                  milkWithdrawalDays=wait_d, withdrawalUntil=iso(withdraw))
    report.append({"sheet": "Ветжурнал", "rows": len(S["Ветжурнал"]), "linked": len(S["Ветжурнал"]) - unl,
                   "unlinked": unl, "fixed": sum(v for k, v in st.items() if "неоднозначна" not in k),
                   "notes": dict(st)})

    # ---------------- ветмероприятия
    st = Counter()
    unl = 0
    for d_raw, inzh_raw, what, drug, series, res, *_ in S["Ветмероприятия"]:
        d = parse_date(d_raw)
        a = by_inzh_at(inzh_raw, d)
        if not a:
            unl += 1
            continue
        r = norm_result(res)
        if res is not None and r != res:
            st["результат → справочник"] += 1
        add_event(a, d, "vet", what, role="ветврач", source="Ветмероприятия (акты)",
                  drug=drug, series=series, result=r)
    report.append({"sheet": "Ветмероприятия", "rows": len(S["Ветмероприятия"]),
                   "linked": len(S["Ветмероприятия"]) - unl, "unlinked": unl,
                   "fixed": sum(st.values()), "notes": dict(st)})

    # ---------------- перемещения
    st = Counter()
    unl = 0
    for d_raw, inv, src, dst, why, *_ in S["Перемещения"]:
        d = parse_date(d_raw)
        a = by_inv_at(inv, d)
        if not a:
            unl += 1
            continue
        ns, nd = norm_group(src), norm_group(dst)
        if (src and ns != src) or (dst and nd != dst):
            st["группа → справочник"] += 1
        add_event(a, d, "move", f"Перевод: {ns or '—'} → {nd or '—'}", role="бригадир",
                  source="Перемещения (бригадиры)", fromGroup=ns, toGroup=nd, reason=why)
    report.append({"sheet": "Перемещения", "rows": len(S["Перемещения"]), "linked": len(S["Перемещения"]) - unl,
                   "unlinked": unl, "fixed": sum(st.values()), "notes": dict(st)})
    report.append({"sheet": "Быки", "rows": len(S["Быки"]), "linked": len(bulls), "unlinked": 0, "fixed": 0, "notes": {}})

    # ---------------------------------------------------------- вычисления по животному
    inv_reuse = {inv for inv, c in by_inv.items() if len(c) > 1}
    for a in animals:
        a["events"].sort(key=lambda e: (e["date"] or "", e["id"]))
        evs = a["events"]
        D = lambda e: date.fromisoformat(e["date"]) if e["date"] else None
        dep = a["departure"]["_date"] if a["departure"] else None
        in_herd = dep is None
        a["inHerd"] = in_herd

        # текущая группа — по последнему перемещению
        moves = [e for e in evs if e["type"] == "move"]
        for k, e in enumerate(moves):
            if not e.get("toGroup") and k > 0 and moves[k - 1].get("toGroup") == "Госпиталь":
                e["toGroup"] = moves[k - 1].get("fromGroup")
                e["inferred"] = True
                e["title"] = f"Перевод: {e.get('fromGroup') or '—'} → {e['toGroup'] or '—'} (восстановлено)"
        last_group = moves[-1].get("toGroup") if moves else None
        a["group"] = last_group or a["registryGroup"] if in_herd else None
        a["category"] = CATEGORY.get(a["group"]) if a["group"] else None

        # статус
        if in_herd:
            status = "в стаде"
        else:
            k = (a["departure"]["kind"] or "").lower()
            if "гибель" in k:
                status = "пала" if a["sex"] == "female" else "пал"
            elif "выбраков" in k:
                status = "выбракована" if a["sex"] == "female" else "выбракован"
            else:
                status = "продана" if a["sex"] == "female" else "продан"
        a["status"] = status

        calvings = [e for e in evs if e["type"] == "calving"]
        milks = [e for e in evs if e["type"] == "milk"]
        insems = [e for e in evs if e["type"] == "insemination"]
        treats = [e for e in evs if e["type"] == "treatment"]
        vets = [e for e in evs if e["type"] == "vet"]

        a["lactation"] = calvings[-1].get("lactation") if calvings else 0
        last_calv = D(calvings[-1]) if calvings else None
        dry = None
        if last_calv:
            dm = [e for e in moves if D(e) > last_calv and (e.get("reason") == "запуск" or e.get("toGroup") == "Сухостой")]
            dry = D(dm[0]) if dm else None
        a["lactating"] = bool(in_herd and last_calv and not dry and a["group"] in MILKING_GROUPS | {"Госпиталь"})
        a["lastCalving"] = iso(last_calv)
        a["dim"] = (TODAY - last_calv).days if a["lactating"] else None
        lm = milks[-1] if milks else None
        a["lastMilk"] = {"date": lm["date"], "kg": lm["milk"], "scc": lm.get("scc")} if lm else None

        # воспроизводство
        a["pregnant"] = False
        a["expectedCalving"] = None
        post = [e for e in insems if not last_calv or D(e) > last_calv]
        if post:
            li = post[-1]
            if li.get("uziResult") == "стельная":
                abort = [t for t in treats if D(t) > D(li) and "прерыв" in (t.get("diagnosis") or "").lower()]
                if not abort:
                    a["pregnant"] = True
                    a["expectedCalving"] = iso(D(li) + timedelta(days=280))
        a["inseminationsSinceCalving"] = len(post)
        a["lastInsemination"] = ({"date": post[-1]["date"], "uziResult": post[-1].get("uziResult"),
                                  "bull": post[-1].get("bull")} if post else None)

        # вывод молока (доп. функция: молоко с антибиотиком не в общий танк)
        wd = [t for t in treats if t.get("withdrawalUntil")]
        a["withdrawalUntil"] = None
        if wd:
            last_w = max(wd, key=lambda t: t["withdrawalUntil"])
            if date.fromisoformat(last_w["withdrawalUntil"]) >= TODAY and in_herd:
                a["withdrawalUntil"] = last_w["withdrawalUntil"]
                a["withdrawalDrug"] = last_w.get("drug")

        # -------------------------------------------------- предупреждения
        W = a["warnings"]

        def warn(code, level, text, **extra):
            W.append({"code": code, "level": level, "text": text, **extra})

        if not a["inzh"]:
            warn("inzh_invalid", "high", f"ИНЖ отсутствует или не по формату: «{a['inzhRaw'] or '—'}»")
        elif a["inzhRaw"]:
            warn("inzh_fixed", "info", f"ИНЖ в реестре записан как «{a['inzhRaw']}» — исправлено на {a['inzh']}")
        if a["inzh"] and inzh_count[a["inzh"]] > 1:
            warn("inzh_duplicate", "high", f"ИНЖ {a['inzh']} в реестре у {inzh_count[a['inzh']]} животных")
        if a["origin"] == "собственного воспроизводства" and not a["mother"]:
            warn("no_mother", "medium", "Своё воспроизводство, но мать не указана")
        if a["origin"] == "собственного воспроизводства" and not a["father"]:
            warn("no_father", "medium", "Своё воспроизводство, но отец не указан")
        if a["inv"] in inv_reuse:
            others = [x for x in by_inv[a["inv"]] if x is not a]
            warn("inv_reused", "info",
                 f"Инв. № {a['inv']} носили и другие животные: " +
                 ", ".join(f"{x['inzh'] or '—'} ({x['birth'].year if x['birth'] else '?'} г.р.)" for x in others))

        rs = (a["registryStatus"] or "").lower()
        if rs == "в стаде" and not in_herd:
            warn("status_conflict", "medium", f"В реестре «в стаде», но есть акт выбытия от {a['departure']['date']}")
        if rs and rs != "в стаде" and in_herd:
            warn("no_disposal_act", "medium", f"В реестре «{a['registryStatus']}», но акта выбытия нет")

        if in_herd:
            if not a["registryGroup"]:
                warn("no_group", "info", f"В реестре группа не указана (по перемещениям: {a['group'] or '—'})")
            elif last_group and a["registryGroup"] != last_group:
                warn("group_conflict", "info", f"Группа в реестре «{a['registryGroup']}», по перемещениям «{last_group}»")

            # пропуски контрольных доек в каждой лактации внутри периода учёта
            tested_months = {e["date"][:7] for e in milks}
            uniq_calv = []
            for c in calvings:
                if not uniq_calv or c["date"] != uniq_calv[-1]["date"]:
                    uniq_calv.append(c)
            for k, c in enumerate(uniq_calv):
                c0 = D(c)
                nxt = D(uniq_calv[k + 1]) if k + 1 < len(uniq_calv) else None
                dm = [e for e in moves if D(e) > c0 and (nxt is None or D(e) < nxt)
                      and (e.get("reason") == "запуск" or e.get("toGroup") == "Сухостой")]
                if dm:
                    end = D(dm[0])
                elif nxt:
                    end = nxt
                elif a["lactating"]:
                    end = TODAY
                else:
                    continue
                start = c0 + timedelta(days=35)
                if start < date(2022, 6, 1):
                    start = date(2022, 6, 1)
                y, m = start.year, start.month
                while True:
                    m_first = date(y, m, 1)
                    m_last = (date(y + (m == 12), (m % 12) + 1, 1) - timedelta(days=1))
                    if m_last > end - timedelta(days=5) or m_last > TODAY:
                        break
                    key = f"{y:04d}-{m:02d}"
                    if key not in tested_months and m_first >= start.replace(day=1):
                        warn("milk_gap", "high", f"Нет контрольной дойки за {RU_MONTHS[m - 1]} {y}",
                             month=key, lactation=c.get("lactation"))
                    y, m = (y + 1, 1) if m == 12 else (y, m + 1)

            for e in insems:
                if not e.get("uziResult") and D(e) < TODAY - timedelta(days=35):
                    later = [x for x in insems if D(x) > D(e)]
                    if not later or D(later[0]) - D(e) > timedelta(days=60):
                        warn("no_uzi", "medium", f"Осеменение {fmt(D(e))}: нет результата УЗИ", refId=e["id"])
            if a["pregnant"] and a["expectedCalving"]:
                exp = date.fromisoformat(a["expectedCalving"])
                if exp + timedelta(days=21) < TODAY:
                    warn("calving_overdue", "high", f"Отёл ожидался {fmt(exp)} — записи об отёле нет")
            for c in calvings:
                if not c.get("calfWeight") and "не выжил" not in (c.get("note") or ""):
                    warn("calf_no_weight", "info", f"Отёл {fmt(D(c))}: не записан вес телёнка", refId=c["id"])

            age_days = (TODAY - a["birth"]).days if a["birth"] else 0
            if age_days > 400:
                for test in ("Туберкулинизация", "Исследование на бруцеллёз"):
                    last = [e for e in vets if e["title"] == test]
                    if not last or date.fromisoformat(last[-1]["date"]) < TODAY - timedelta(days=400):
                        warn("vet_overdue", "high",
                             f"{test}: последняя {fmt(date.fromisoformat(last[-1]['date'])) if last else 'не проводилась'}"
                             " — просрочено (раз в год)", test=test)
        seen = set()
        for e in evs:
            if e["type"] in ("calving", "insemination", "treatment", "milk"):
                key = (e["type"], e["date"], e.get("milk"), e.get("diagnosis"), e.get("bull"))
                if key in seen:
                    label = {"calving": "отёл", "insemination": "осеменение", "treatment": "лечение",
                             "milk": "контрольная дойка"}[e["type"]]
                    warn("duplicate", "medium", f"Дубль записи: {label} {fmt(D(e))} внесён дважды",
                         refId=e["id"])
                    e["duplicate"] = True
                seen.add(key)
            if e["type"] == "milk" and not e.get("milk"):
                warn("milk_zero", "medium", f"Контрольная дойка {fmt(D(e))}: удой 0 кг — проверить", refId=e["id"])
            if e["type"] == "move" and e.get("inferred"):
                warn("move_no_dest", "info", f"Перевод {fmt(D(e))}: в журнале не указано, куда; "
                     f"восстановлено — вернулась в «{e['toGroup']}»", refId=e["id"])
            elif e["type"] == "move" and not e.get("toGroup"):
                warn("move_no_dest", "medium", f"Перевод {fmt(D(e))}: не указано, куда переведено", refId=e["id"])
        if a.get("restored"):
            warn("not_in_registry", "medium", "Животного нет в реестре — восстановлено из журнала отёлов")
        for e in vets:
            if e.get("result") == "положительно":
                warn("positive_test", "critical", f"{e['title']} {fmt(D(e))}: ПОЛОЖИТЕЛЬНЫЙ результат", refId=e["id"])

    # ---------------------------------------------------------- вывод
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "a").mkdir(exist_ok=True)
    for old in (OUT / "a").glob("*.json"):
        old.unlink()

    summary_keys = ["id", "inv", "inzh", "inzhRaw", "name", "sex", "breed", "birth", "origin", "group", "category",
                    "status", "inHerd", "lactation", "lactating", "dim", "lastCalving", "lastMilk", "pregnant",
                    "expectedCalving", "withdrawalUntil", "withdrawalDrug", "inseminationsSinceCalving", "mother",
                    "lastInsemination", "restored"]

    def ser(v):
        if isinstance(v, date):
            return v.isoformat()
        raise TypeError(type(v))

    summaries = []
    for a in animals:
        if a["departure"]:
            a["departure"].pop("_date", None)
        s = {k: a.get(k) for k in summary_keys}
        s["fatherName"] = a["father"]["name"] if a["father"] else None
        s["departure"] = a["departure"]
        s["warnings"] = [{"code": w["code"], "level": w["level"], "text": w["text"]} for w in a["warnings"]]
        summaries.append(s)
        detail = {k: v for k, v in a.items() if not k.startswith("_")}
        (OUT / "a" / f"{a['id']}.json").write_text(json.dumps(detail, ensure_ascii=False, default=ser), "utf-8")

    (OUT / "animals.json").write_text(json.dumps(summaries, ensure_ascii=False, default=ser), "utf-8")

    # ---------------- сводка по стаду
    herd = [s for s in summaries if s["inHerd"]]
    groups = []
    for g in GROUP_ORDER + sorted({s["group"] for s in herd if s["group"] and s["group"] not in GROUP_ORDER}):
        mem = [s for s in herd if s["group"] == g]
        if not mem:
            continue
        recent = [s["lastMilk"]["kg"] for s in mem if s["lastMilk"] and s["lastMilk"]["date"] >= iso(TODAY - timedelta(days=45))]
        groups.append({
            "group": g, "category": CATEGORY.get(g, "Прочее"), "count": len(mem),
            "female": sum(s["sex"] == "female" for s in mem),
            "pregnant": sum(s["pregnant"] for s in mem),
            "withWarnings": sum(any(w["level"] in ("high", "critical", "medium") for w in s["warnings"]) for s in mem),
            "withdrawal": sum(bool(s["withdrawalUntil"]) for s in mem),
            "avgMilk": round(sum(recent) / len(recent), 1) if recent else None,
        })
    no_group = [s for s in herd if not s["group"]]
    if no_group:
        groups.append({"group": "Группа не определена", "category": "Прочее", "count": len(no_group),
                       "female": sum(s["sex"] == "female" for s in no_group), "pregnant": 0,
                       "withWarnings": len(no_group), "withdrawal": 0, "avgMilk": None})

    monthly = defaultdict(lambda: [0, 0.0, 0.0, 0, 0])  # тесты, удой, SCC, SCC>200, тесты с SCC
    for a in animals:
        for e in a["events"]:
            if e["type"] == "milk":
                m = monthly[e["date"][:7]]
                m[0] += 1
                m[1] += e["milk"] or 0
                if e.get("scc"):
                    m[4] += 1
                    m[2] += e["scc"]
                    m[3] += 1 if e["scc"] > 200 else 0
    # месяцы без лабораторных проб — null (разрыв на графике), а не 0
    milk_trend = [{"month": k, "tests": v[0], "avgMilk": round(v[1] / v[0], 1),
                   "avgScc": round(v[2] / v[4]) if v[4] else None,
                   "highSccShare": round(100 * v[3] / v[4], 1) if v[4] else None,
                   "labTests": v[4]} for k, v in sorted(monthly.items())]

    year_ago = TODAY - timedelta(days=365)
    disp = Counter((k, r) for d, k, r in disposals if d and d >= year_ago)
    warn_counts = Counter()
    for s in herd:
        for code in {w["code"] for w in s["warnings"]}:
            warn_counts[code] += 1

    herd_json = {
        "asOf": iso(TODAY),
        "totals": {
            "inHerd": len(herd),
            "female": sum(s["sex"] == "female" for s in herd),
            "male": sum(s["sex"] == "male" for s in herd),
            "lactating": sum(s["lactating"] for s in herd),
            "pregnant": sum(s["pregnant"] for s in herd),
            "withdrawal": sum(bool(s["withdrawalUntil"]) for s in herd),
            "incomplete": sum(any(w["level"] in ("high", "critical", "medium") for w in s["warnings"]) for s in herd),
            "totalEver": len(summaries),
        },
        "groups": groups,
        "milkTrend": milk_trend,
        "disposals12m": [{"kind": k, "reason": r, "count": c} for (k, r), c in disp.most_common()],
        "warningCounts": dict(warn_counts),
        "importReport": report,
        "unresolved": unresolved,
        "bulls": list(bulls.values()),
        "staff": STAFF,
    }
    (OUT / "herd.json").write_text(json.dumps(herd_json, ensure_ascii=False, default=ser, indent=1), "utf-8")

    print(f"животных: {len(summaries)}, в стаде: {len(herd)}")
    print(json.dumps(herd_json["totals"], ensure_ascii=False))
    for r in report:
        print(f"  {r['sheet']:<20} строк {r['rows']:>6}  привязано {r['linked']:>6}  не привязано {r['unlinked']:>4}  исправлено {r['fixed']:>5}")
    print("предупреждения (животных в стаде):", dict(warn_counts.most_common()))


RU_MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
             "ноябрь", "декабрь"]


def fmt(d):
    return d.strftime("%d.%m.%Y") if d else "—"


STAFF = [
    {"name": "Сарсенова А.", "role": "zootech", "title": "Главный зоотехник"},
    {"name": "Иванова Т.", "role": "zootech", "title": "Техник-осеменатор"},
    {"name": "Ахметов Б.", "role": "zootech", "title": "Техник-осеменатор"},
    {"name": "Сейткали Н.", "role": "zootech", "title": "Техник-осеменатор"},
    {"name": "Жумабаев Е.К.", "role": "vet", "title": "Ветврач"},
    {"name": "Ковальчук А.В.", "role": "vet", "title": "Ветврач"},
    {"name": "Нурланова Д.", "role": "vet", "title": "Ветврач"},
    {"name": "Оспанов Р.", "role": "operator", "title": "Оператор доения"},
    {"name": "Ким Л.", "role": "operator", "title": "Оператор родильного отделения"},
    {"name": "Директор комплекса", "role": "manager", "title": "Руководитель"},
]

if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else str(ROOT.parent / "Кейс 1. Набор данных.xlsx")
    main(src)
