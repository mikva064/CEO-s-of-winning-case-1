"""Примеры книг Excel для проверки импорта (данные вымышленные).

    python examples/make_examples.py

1. ferma_A_akkuratnaya.xlsx — аккуратная выгрузка: формат чистый, в данных заложены проблемы фермы
2. ferma_A_gryaznaya.xlsx   — та же ферма, как её сдали бы службы: разные форматы, ошибки, клички вместо номеров
3. slomannyi_fail.xlsx      — нет листа «Ветжурнал», в «Реестре» нет колонки «Пол»
4. ne_excel.xlsx            — текстовый файл с расширением .xlsx
"""

import datetime as dt
import random
from pathlib import Path

import openpyxl

OUT = Path(__file__).parent
END = dt.date(2026, 10, 31)  # дата выгрузки
rnd = random.Random(42)
D = dt.date


def days(n: int) -> dt.date:
    return END - dt.timedelta(days=n)


# ---------------------------------------------------------------- данные фермы

BULLS = [
    ("KZ-HO-0601", "Арыстан", "Голштинская", "Асыл Түлік", "Казахстан"),
    ("200HO12001", "Atlas", "Голштинская", "Semex", "Канада"),
    ("011HO15002", "Bravo", "Голштинская", "Select Sires", "США"),
    ("276HO01003", "Gerd", "Голштинская", "RUW", "Германия"),
    ("KZ-AN-0001", "Қара", "Абердин-ангусская", "Асыл Түлік", "Казахстан"),
]

# Коровы: инв, ИНЖ, кличка, рождение, мать, отец, происхождение, поступление, группа
COWS = [
    (1001, "KZT400000001", "Айгуль", D(2019, 3, 2), None, None, "импорт, Германия", D(2021, 4, 10), "Дойное 1"),
    (1002, "KZT400000002", "Белка", D(2019, 5, 14), None, None, "импорт, Германия", D(2021, 4, 10), "Дойное 1"),
    (1003, "KZT400000003", "Вишня", D(2020, 1, 20), None, None, "покупка, Казахстан", D(2021, 9, 1), "Дойное 1"),
    (1004, "KZT400000004", "Галка", D(2020, 2, 11), None, None, "покупка, Казахстан", D(2021, 9, 1), "Госпиталь"),
    (1005, "KZT400000005", "Дина", D(2020, 4, 3), None, None, "покупка, Казахстан", D(2021, 9, 1), "Дойное 2"),
    (1006, "KZT400000006", "Жулдыз", D(2020, 6, 9), None, None, "импорт, Германия", D(2021, 4, 10), "Дойное 2"),
    (1007, "KZT400000007", "Ромашка", D(2020, 8, 22), None, None, "покупка, Казахстан", D(2021, 9, 1), "Дойное 2"),
    (1008, "KZT400000008", "Звёздочка", D(2021, 1, 5), 1001, "200HO12001", "собственное", None, "Раздой"),
    (1009, "KZT400000009", "Сауле", D(2021, 3, 17), 1002, "KZ-HO-0601", "собственное", None, "Дойное 1"),
    (1010, "KZT400000010", "Луна", D(2021, 5, 2), 1003, "011HO15002", "собственное", None, "Дойное 2"),
    (1011, "KZT400000011", "Майка", D(2021, 7, 30), 1005, "200HO12001", "собственное", None, "Раздой"),
    (1012, "KZT400000012", "Нұрлы", D(2021, 9, 12), 1006, "200HO12001", "собственное", None, "Сухостой"),
    (1013, "KZT400000013", "Белка", D(2022, 2, 1), 1001, "KZ-HO-0601", "собственное", None, "Дойное 1"),
    (1014, "KZT400000014", "Пчёлка", D(2022, 3, 8), 1002, "276HO01003", "собственное", None, "Дойное 2"),
    (1015, "KZT400000015", "Ягодка", D(2022, 4, 19), 1003, "200HO12001", "собственное", None, "Дойное 1"),
    (1016, "KZT400000016", "Тамара", D(2022, 6, 1), 1004, "011HO15002", "собственное", None, "Раздой"),
]
# Тёлки (дочери с известными отцами)
HEIFERS = [
    (2001, "KZT400000101", "Аяна", D(2024, 9, 1), 1008, "KZ-HO-0601", "Тёлки случного возраста"),
    (2002, "KZT400000102", "Сара", D(2024, 10, 5), 1011, "200HO12001", "Тёлки случного возраста"),  # отец Atlas
    (2003, "KZT400000103", "Дана", D(2024, 11, 12), 1009, "276HO01003", "Тёлки случного возраста"),
    (2004, "KZT400000104", "Ақбота", D(2025, 2, 2), 1010, "200HO12001", "Тёлки 6-12 мес"),
]
DISPOSED = [  # инв, ИНЖ, кличка, рождение, статус, дата, вид, причина, вес
    (900, "KZT400000900", "Зорька", D(2017, 2, 2), "выбракована", D(2025, 3, 10), "вынужденная выбраковка", "хронический мастит", 540),
    (901, "KZT400000901", None, D(2025, 6, 1), "продан", D(2025, 11, 20), "продажа", "реализация бычков на откорм", 180),
    (902, "KZT400000902", "Кнопка", D(2018, 5, 5), "погибла", D(2026, 2, 14), "гибель", "травма", None),
]

TECHS = ["Ахметов Б.", "Иванова Т."]
VETS = ["Жумабаев Е.", "Нурланова Д."]


def build_farm():
    """→ словарь листов с «правильными» строками (без шапок)."""
    reg, ins, calv, milk, treat, vet, move, disp = [], [], [], [], [], [], [], []
    for inv, inzh, name, birth, mother, father, origin, arrival, group in COWS:
        reg.append([inv, inzh, name, "тёлка", "Голштинская", birth, mother, father, origin,
                    "DE 014 0000%04d" % inv if origin.startswith("импорт") else None, arrival, group, "в стаде", None])
    for inv, inzh, name, birth, mother, father, group in HEIFERS:
        reg.append([inv, inzh, name, "тёлка", "Голштинская", birth, mother, father, "собственное", None, None, group, "в стаде", None])
    for inv, inzh, name, birth, status, ddate, kind, reason, weight in DISPOSED:
        sex = "бычок" if inv == 901 else "тёлка"
        reg.append([inv, inzh, name, sex, "Голштинская", birth, None, None, "собственное", None, None, None, status, None])
        disp.append([ddate, inzh, inv, kind, reason, weight, f"{inv - 880}/{ddate:%y}"])

    calf_inv = 3001
    for idx, (inv, *_rest) in enumerate(COWS):
        group = COWS[idx][8]
        # последний отёл: от 20 до 300 дней назад; у сухостойной — давно
        last_calving = days(330 if group == "Сухостой" else 20 + (idx * 37) % 280)
        prev_calving = last_calving - dt.timedelta(days=395)
        for n, cdate in ((1, prev_calving), (2, last_calving)):
            # осеменение за 283 дня до отёла (кроме 1016 — отёл без записи об осеменении)
            if not (inv == 1016 and n == 2):
                bull = BULLS[(idx + n) % 4][0]
                ins.append([cdate - dt.timedelta(days=283), inv, bull, None, TECHS[idx % 2], "наблюдение",
                            cdate - dt.timedelta(days=250), "стельная"])
            sex = "т" if (idx + n) % 2 else "б"
            calv.append([cdate, inv, n, "лёгкий" if idx % 3 else "с помощью", sex, 30 + idx % 10,
                         calf_inv if n == 2 and cdate > days(200) else None, None])
            if n == 2 and cdate > days(200):
                reg.append([calf_inv, "KZT4000%05d" % calf_inv, None, "тёлка" if sex == "т" else "бычок", "Голштинская",
                            cdate, inv, ins[-1][2] if ins and ins[-1][1] == inv else None, "собственное", None, None,
                            "Телята до 3 мес", "в стаде", None])
                calf_inv += 1
        if inv == 1003:  # задвоенный отёл (ошибка учёта)
            calv.append(list(calv[-1]))
        # контрольные дойки раз в месяц после последнего отёла
        if group != "Сухостой":
            d = last_calving + dt.timedelta(days=12)
            k = 0
            while d <= END:
                if not (inv == 1015 and k == 2):  # 1015 — пропущенная контрольная дойка
                    scc = 90 + rnd.randint(0, 120)
                    if inv == 1009:
                        scc = (150, 320, 560, 610, 640, 700, 720, 750, 760, 770)[min(k, 9)]
                    milk.append([inv, d, round(38 - k * 1.4 + rnd.uniform(-2, 2), 1), round(3.6 + rnd.uniform(0, .5), 2),
                                 round(3.1 + rnd.uniform(0, .3), 2), scc, (d - last_calving).days])
                k += 1
                d += dt.timedelta(days=30)
        # новое осеменение после отёла (кроме совсем свежих)
        if (END - last_calving).days > 70 and group != "Сухостой":
            first = last_calving + dt.timedelta(days=60)
            if inv == 1007:  # повторные неудачи: 4 осеменения подряд, все яловые
                for j in range(4):
                    dd = first + dt.timedelta(days=21 * j)
                    if dd < days(35):
                        ins.append([dd, inv, BULLS[j % 4][0], None, TECHS[j % 2], "наблюдение", dd + dt.timedelta(days=32), "яловая"])
            elif inv == 1015:  # осеменена, результата УЗИ нет
                ins.append([days(60), inv, "276HO01003", None, TECHS[0], "синхронизация", None, None])
            elif inv == 1012 or inv == 1011:  # дочь Atlas осеменена Atlas — близкородственное спаривание
                ins.append([max(first, days(120)), inv, "200HO12001", None, TECHS[1], "наблюдение", max(first, days(120)) + dt.timedelta(days=33), "стельная"])
            elif (END - first).days > 40:
                ins.append([first, inv, BULLS[(idx + 3) % 4][0], "да" if idx % 4 == 0 else None, TECHS[idx % 2], "наблюдение",
                            first + dt.timedelta(days=33), "стельная" if idx % 3 else "яловая"])
    # тёлки: первые осеменения
    ins.append([days(40), 2001, "011HO15002", "да", TECHS[0], "синхронизация", None, None])

    # ветжурнал: в исходнике животное записано номером и/или кличкой
    treat += [
        [days(2), "1004 Галка", "Мастит клинический", "Мастиет форте", "1 шприц", "интрацистернально", 4, 5, VETS[0]],
        [days(150), "1007", "Эндометрит", "Метромакс", "1 палочка", "внутриматочно", 3, 0, VETS[1]],
        [days(90), "1016 Тамара", "Хромота", "Флунекс + расчистка", "по схеме", "местно/в/м", 3, 7, VETS[0]],
        [days(200), "1009", "Мастит клинический", "Мастиет форте", "1 шприц", "интрацистернально", 4, 5, VETS[1]],
    ]
    # ветмероприятия: исследования раз в год
    for inv, inzh, *_ in COWS + [(h[0], h[1]) for h in HEIFERS]:
        for year in (2024, 2025):
            res = "положительно" if inv == 1010 and year == 2025 else "отрицательно"
            vet.append([D(year, 11, 20), inzh, "Исследование на лейкоз", "РИД", f"{year % 100}-11", res])
        vet.append([D(2026, 9, 19), inzh, "Вакцинация против ящура", "Вакцина против ящура инактив.", "68-26", None])
    # перемещения
    move += [
        [days(2), 1004, "Дойное 1", "Госпиталь", "лечение"],
        [days(330), 1012, "Дойное 2", "Сухостой", "запуск"],
        [days(25), 1008, "Родильное отделение", "Раздой", "после отёла"],
    ]
    return {"reg": reg, "ins": ins, "calv": calv, "milk": milk, "treat": treat, "vet": vet, "move": move, "disp": disp}


HEAD = {
    "Быки": ("Код", "Кличка", "Порода", "Поставщик", "Страна"),
    "Реестр": ("Инв. №", "ИНЖ", "Кличка", "Пол", "Порода", "Дата рождения", "Мать", "Отец", "Происхождение",
               "Номер страны происхождения", "Дата поступления", "Группа", "Статус", "Примечание"),
    "Осеменения": ("Дата", "Инв. №", "Бык", "Семя с заданным полом", "Техник", "Как выявили готовность", "Дата УЗИ", "Результат УЗИ"),
    "Отёлы": ("Дата отёла", "Инв. № коровы", "№ лактации", "Ход отёла", "Пол телёнка", "Вес телёнка, кг", "Инв. № телёнка", "Примечание"),
    "Контрольные дойки": ("Animal ID", "Test date", "Milk (kg)", "Fat (%)", "Protein (%)", "SCC (x1000/ml)", "DIM"),
    "Ветжурнал": ("Дата", "Животное", "Диагноз", "Препарат", "Доза", "Способ введения", "Курс, дн.", "Ожидание по молоку, дн.", "Ветврач"),
    "Ветмероприятия": ("Дата", "ИНЖ", "Мероприятие", "Препарат / метод", "Серия", "Результат"),
    "Перемещения": ("Дата", "Инв. №", "Откуда", "Куда", "Основание"),
    "Выбытие": ("Дата", "ИНЖ", "Инв. №", "Вид выбытия", "Причина", "Живой вес, кг", "Акт №"),
}
KEYS = {"Реестр": "reg", "Осеменения": "ins", "Отёлы": "calv", "Контрольные дойки": "milk",
        "Ветжурнал": "treat", "Ветмероприятия": "vet", "Перемещения": "move", "Выбытие": "disp"}


def save(path: Path, sheets: dict[str, list]) -> None:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for row in rows:
            ws.append(list(row))
    wb.save(path)


def accurate(farm) -> dict:
    sheets = {"Быки": [HEAD["Быки"], *BULLS]}
    for title, key in KEYS.items():
        sheets[title] = [HEAD[title], *farm[key]]
    return sheets


# ---------------------------------------------------------------- «грязная» выгрузка

def _date_text(d: dt.date, i: int):
    return (d, d.strftime("%d.%m.%Y"), d.isoformat(), d.strftime("%d/%m/%Y"), d.strftime("%d.%m.%y"))[i % 5]


def _messy_inzh(inzh: str, i: int) -> str:
    if i % 4 == 1:
        return inzh.lower()
    if i % 4 == 2:
        return f"{inzh[:2]} {inzh[2:4]} {inzh[4:]}"  # «KZ T4 0000001»
    if i % 4 == 3:
        return inzh[2:]  # потеряно «KZ»
    return inzh


def dirty(farm) -> dict:
    groups = {"Дойное 1": "дойн.1", "Дойное 2": "Дойная гр. 2", "Сухостой": "сухостойные"}
    reg = []
    for i, r in enumerate(farm["reg"]):
        r = list(r)
        r[1] = _messy_inzh(r[1], i)
        r[3] = {0: r[3], 1: "т" if r[3] == "тёлка" else "б", 2: "тёлочка" if r[3] == "тёлка" else "бычок"}[i % 3]
        r[4] = ("Голштинская", "голшт.", "голштинская")[i % 3]
        r[5] = _date_text(r[5], i)
        r[0] = float(r[0])  # инв. № как число с плавающей точкой (так Excel хранит)
        r[11] = groups.get(r[11], r[11])
        reg.append(r)
    # инв. № 900 потом выдали новой тёлке: номер использован повторно
    reg.append([900.0, "KZT400000950", "Жаннат", "т", "голшт.", "05.05.2026", 1013.0, "KZ-HO-0601", "собственное",
                None, None, "Телята до 3 мес", "в стаде", None])
    # колонки переставлены, заголовки чуть другие
    reg_head = ("ИНЖ", "Инв.№", "Кличка", "Пол", "Порода", "Дата рождения ", "Мать", "Отец", "Происхождение",
                "Номер страны происхождения", "Дата поступления", "Группа", "Статус", "Примечание")
    reg = [[r[1], r[0], *r[2:]] for r in reg]

    ins = []
    for i, r in enumerate(farm["ins"]):
        r = list(r)
        r[0] = _date_text(r[0], i)
        bull = next(b for b in BULLS if b[0] == r[2])
        r[2] = (bull[0], bull[1], f"{bull[1]} ({bull[0]})", bull[1].upper())[i % 4]
        ins.append(r)
    ins.append([days(100), 1005.0, "Неизвестный бык", None, TECHS[0], "наблюдение", None, None])  # нет в справочнике

    calv = [[_date_text(r[0], i), *r[1:]] for i, r in enumerate(farm["calv"])]
    calv.append([days(30), 1014.0, 3.0, "лёгкий", "б", 33.0, 3099.0, None])  # телёнка 3099 нет в реестре

    milk = []
    for i, r in enumerate(farm["milk"]):
        r = list(r)
        r[1] = _date_text(r[1], i)
        if i % 3 == 0:
            r[2] = str(r[2]).replace(".", ",")  # «24,3» текстом
        milk.append(r)
    milk.append([1006.0, days(5).isoformat(), 0, 3.7, 3.2, 150, 100])  # удой 0 кг
    milk.append([1006.0, "31.02.2026", 30.1, 3.7, 3.2, 150, 100])  # такой даты нет
    milk.append([9999.0, days(5).isoformat(), 25.0, 3.7, 3.2, 150, 100])  # животного нет в реестре
    milk.append([None, None, None, None, None, None, None])  # пустая строка

    treat = [list(r) for r in farm["treat"]]
    treat.append([days(60), "Белка", "Пододерматит", "Флунекс + расчистка", "по схеме", "местно/в/м", 3, 7, VETS[0]])  # двух «Белок»
    treat.append([days(45), "Ромашка", "Кетоз", "Пропиленгликоль", "300 мл", "перорально", 5, 0, VETS[1]])  # одна — найдётся
    vet = [[_date_text(r[0], i), _messy_inzh(r[1], i), r[2], r[3], r[4], ("отр." if r[5] == "отрицательно" else r[5])] for i, r in enumerate(farm["vet"])]
    vet.append([days(40), "KZT999999999", "Туберкулинизация", "ППД-туберкулин", "21-26", "отр."])  # чужой ИНЖ
    move = [[_date_text(r[0], i), float(r[1]), groups.get(r[2], r[2]), groups.get(r[3], r[3]), r[4]] for i, r in enumerate(farm["move"])]
    move.append([days(10), 1013.0, "Дойное 1", None, "по удою"])  # куда — не указано
    disp = [[_date_text(r[0], i), _messy_inzh(r[1], i), *r[2:]] for i, r in enumerate(farm["disp"])]

    return {
        "быки": [HEAD["Быки"], *BULLS],
        "РЕЕСТР ": [reg_head, *reg],
        "Осеменения": [HEAD["Осеменения"], *ins],
        "Отёлы": [HEAD["Отёлы"], *calv],
        "Контрольные дойки": [("Инв. №", "Дата", "Удой, кг", "Жир, %", "Белок, %", "СК, тыс./мл", "День лактации"), *milk],
        "Ветжурнал": [HEAD["Ветжурнал"], *treat],
        "Ветмероприятия": [HEAD["Ветмероприятия"], *vet],
        "Перемещения": [HEAD["Перемещения"], *move],
        "Выбытие": [HEAD["Выбытие"], *disp],
        "Лист1": [("заметки зоотехника",), ("не забыть сдать отчёт",)],
    }


def broken(farm) -> dict:
    sheets = accurate(farm)
    del sheets["Ветжурнал"]
    head = list(HEAD["Реестр"])
    pos = head.index("Пол")
    sheets["Реестр"] = [[c for j, c in enumerate(r) if j != pos] for r in sheets["Реестр"]]
    return sheets


if __name__ == "__main__":
    farm = build_farm()
    save(OUT / "ferma_A_akkuratnaya.xlsx", accurate(farm))
    save(OUT / "ferma_A_gryaznaya.xlsx", dirty(farm))
    save(OUT / "slomannyi_fail.xlsx", broken(farm))
    (OUT / "ne_excel.xlsx").write_text("Это не Excel, а текст с другим расширением", encoding="utf-8")
    for key, rows in farm.items():
        print(f"{key}: {len(rows)}")
