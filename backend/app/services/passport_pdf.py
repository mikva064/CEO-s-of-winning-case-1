"""PDF паспорта животного для ветконтроля и продажи.

Документ собирается из того же `PassportOut`, что отдаёт API, поэтому в нём ровно те данные,
что видны в системе. На первой странице — QR-код со ссылкой на страницу проверки подлинности.
"""

from __future__ import annotations

import datetime as dt
import io
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    CondPageBreak,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.config import settings
from app.models import Animal
from app.schemas import PassportOut
from app.services.analytics import plural

FONT = "PassportSans"
FONT_BOLD = "PassportSans-Bold"

ACCENT = colors.HexColor("#1f5f3f")
MUTED = colors.HexColor("#5f6b66")
GRID = colors.HexColor("#c9d3ce")
HEADER_BG = colors.HexColor("#e8efeb")
WARN_BG = colors.HexColor("#fff1d6")
ALERT_BG = colors.HexColor("#fde2e1")
OK_BG = colors.HexColor("#e3f3e8")

PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 15 * mm
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN

SEX = {"female": "женский", "male": "мужской"}
STATUS = {
    "in_herd": "в стаде",
    "sold": "продано",
    "culled": "выбраковано",
    "dead": "пало",
    "disposed": "выбыло",
}
REPRO = {
    "pregnant": "стельная",
    "open": "яловая",
    "awaiting_check": "осеменена, ждёт УЗИ",
    "not_inseminated": "не осеменена после отёла",
}
ULTRASOUND = {"pregnant": "стельная", "open": "яловая"}
DISPOSAL = {"sale": "продажа", "cull": "выбраковка", "death": "падёж"}


class FontNotFound(RuntimeError):
    pass


def _font_candidates() -> list[tuple[str, str | None]]:
    windows = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    return [
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        (str(windows / "arial.ttf"), str(windows / "arialbd.ttf")),
        (
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        ("/Library/Fonts/Arial Unicode.ttf", None),
    ]


@lru_cache(maxsize=1)
def register_fonts() -> None:
    """Подключить TTF-шрифт с кириллицей (встроенные шрифты PDF кириллицу не умеют)."""
    candidates = _font_candidates()
    if settings.pdf_font_path:
        candidates.insert(0, (settings.pdf_font_path, settings.pdf_font_bold_path))
    for regular, bold in candidates:
        if Path(regular).is_file():
            pdfmetrics.registerFont(TTFont(FONT, regular))
            bold_path = bold if bold and Path(bold).is_file() else regular
            pdfmetrics.registerFont(TTFont(FONT_BOLD, bold_path))
            pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=FONT_BOLD)
            return
    raise FontNotFound(
        "Не найден шрифт с кириллицей для PDF. Установите DejaVu Sans "
        "(apt install fonts-dejavu-core) или укажите PDF_FONT_PATH в .env"
    )


# ---------- Стили и мелкие помощники ----------


@dataclass(frozen=True)
class _Styles:
    title: ParagraphStyle
    subtitle: ParagraphStyle
    h2: ParagraphStyle
    body: ParagraphStyle
    small: ParagraphStyle
    cell: ParagraphStyle
    cell_bold: ParagraphStyle
    label: ParagraphStyle


@lru_cache(maxsize=1)
def _styles() -> _Styles:
    base = ParagraphStyle("base", fontName=FONT, fontSize=9, leading=11.5, alignment=TA_LEFT)
    return _Styles(
        title=ParagraphStyle("title", parent=base, fontName=FONT_BOLD, fontSize=17, leading=21, textColor=ACCENT),
        subtitle=ParagraphStyle("subtitle", parent=base, fontSize=10.5, leading=14),
        h2=ParagraphStyle(
            "h2", parent=base, fontName=FONT_BOLD, fontSize=11.5, leading=15,
            textColor=ACCENT, spaceBefore=9, spaceAfter=4,
        ),
        body=base,
        small=ParagraphStyle("small", parent=base, fontSize=7.5, leading=9.5, textColor=MUTED),
        cell=ParagraphStyle("cell", parent=base, fontSize=8, leading=10),
        cell_bold=ParagraphStyle("cell_bold", parent=base, fontName=FONT_BOLD, fontSize=8, leading=10),
        label=ParagraphStyle("label", parent=base, fontSize=8, leading=10, textColor=MUTED),
    )


def _d(value: dt.date | None) -> str:
    return value.strftime("%d.%m.%Y") if value else "—"


def _t(value) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _p(text, style: ParagraphStyle | None = None) -> Paragraph:
    return Paragraph(escape(_t(text)), style or _styles().cell)


def _age(birth: dt.date | None, on: dt.date) -> str:
    if not birth or birth > on:
        return "—"
    months = (on.year - birth.year) * 12 + on.month - birth.month - (on.day < birth.day)
    years, months = divmod(months, 12)
    parts = []
    if years:
        parts.append(plural(years, "год", "года", "лет"))
    parts.append(f"{months} мес.")
    return " ".join(parts)


def _animal_ref(inv: int | None, inzh: str | None, name: str | None) -> str:
    parts = [f"инв. № {inv}" if inv else None, inzh, f"«{name}»" if name else None]
    return ", ".join(p for p in parts if p) or "—"


def _bull_ref(bull) -> str:
    if bull is None:
        return "—"
    name = f"«{bull.name}»" if bull.name else None
    return ", ".join(p for p in (bull.code, name, bull.breed) if p)


def _table(headers: list[str], rows: list[list], widths: list[float], empty: str = "Записей нет"):
    styles = _styles()
    if not rows:
        return _p(empty, styles.label)
    total = sum(widths)
    col_widths = [CONTENT_WIDTH * w / total for w in widths]
    data = [[_p(h, styles.cell_bold) for h in headers]]
    data += [[cell if isinstance(cell, Paragraph) else _p(cell) for cell in row] for row in rows]
    table = LongTable(data, colWidths=col_widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
        ("GRID", (0, 0), (-1, -1), 0.4, GRID),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def _key_values(pairs: list[tuple[str, str]], width: float, label_share: float = 0.38) -> Table:
    styles = _styles()
    data = [[_p(k, styles.label), _p(v, styles.cell)] for k, v in pairs]
    table = Table(data, colWidths=[width * label_share, width * (1 - label_share)])
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, GRID),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
    ]))
    return table


def _qr(url: str, size: float) -> Drawing:
    widget = QrCodeWidget(url, barLevel="M")
    x1, y1, x2, y2 = widget.getBounds()
    drawing = Drawing(size, size, transform=[size / (x2 - x1), 0, 0, size / (y2 - y1), 0, 0])
    drawing.add(widget)
    return drawing


def _section(title: str, content) -> list:
    # Если до конца страницы мало места, раздел начинается с новой страницы,
    # иначе таблица переносится по строкам (заголовок таблицы повторяется)
    return [CondPageBreak(35 * mm), Paragraph(escape(title), _styles().h2), content]


# ---------- Разделы документа ----------


def _header_block(passport: PassportOut, animal: Animal, verify_url: str, token: str) -> list:
    styles = _styles()
    a = passport.animal
    name = f"«{a.name}»" if a.name else "без клички"
    qr_size = 34 * mm
    left_width = CONTENT_WIDTH - qr_size - 6 * mm

    identity = _key_values(
        [
            ("ИНЖ", a.inzh or "не присвоен"),
            ("Инвентарный №", str(a.inv_number)),
            ("Кличка", a.name or "—"),
            ("Пол", SEX.get(a.sex.value, a.sex.value)),
            ("Порода", a.breed or "—"),
            ("Дата рождения", f"{_d(a.birth_date)} (возраст {_age(a.birth_date, passport.as_of)})"),
            ("Происхождение", a.origin or "—"),
            ("№ в стране происхождения", a.origin_country_number or "—"),
            ("Дата поступления", _d(a.arrival_date)),
            ("Группа", a.group.name if a.group else "—"),
        ],
        left_width,
    )
    qr_block = Table(
        [
            [_qr(verify_url, qr_size)],
            [Paragraph("Проверка подлинности:<br/>наведите камеру телефона", styles.small)],
            [Paragraph(escape(token.split(".")[0] + "·" + token.rsplit(".", 1)[1][:8]), styles.small)],
        ],
        colWidths=[qr_size + 4 * mm],
    )
    qr_block.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))
    top = Table([[identity, qr_block]], colWidths=[left_width + 2 * mm, qr_size + 4 * mm])
    top.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    return [
        Paragraph("Паспорт животного", styles.title),
        Paragraph(escape(f"Крупный рогатый скот · инв. № {a.inv_number} · {name}"), styles.subtitle),
        Spacer(0, 4 * mm),
        top,
        Spacer(0, 3 * mm),
        _status_box(passport),
    ]


def _status_box(passport: PassportOut) -> Table:
    styles = _styles()
    a = passport.animal
    rows: list[tuple[str, str, colors.Color | None]] = []
    if passport.disposal:
        d = passport.disposal
        text = f"{DISPOSAL.get(d.kind.value, d.kind.value)} {_d(d.date)}"
        if d.reason:
            text += f", {d.reason}"
        if d.act_number:
            text += f" (акт № {d.act_number})"
        rows.append(("Статус", f"выбыло: {text}", WARN_BG))
    else:
        rows.append(("Статус", STATUS.get(a.status.value, a.status.value), OK_BG))
    if passport.repro_state in REPRO:
        text = REPRO[passport.repro_state]
        if passport.expected_calving_date:
            text += f", ожидаемый отёл {_d(passport.expected_calving_date)}"
        rows.append(("Воспроизводство", text, None))
    if passport.milk_withdrawal_until:
        rows.append((
            "Молоко",
            f"НЕ СДАВАТЬ до {_d(passport.milk_withdrawal_until)} включительно (срок ожидания после лечения)",
            ALERT_BG,
        ))
    if passport.issues:
        rows.append(("Полнота данных", f"замечаний: {len(passport.issues)} (перечислены в конце документа)", WARN_BG))
    else:
        rows.append(("Полнота данных", "замечаний нет", None))

    data = [[_p(label, styles.label), _p(value, styles.cell_bold)] for label, value, _ in rows]
    table = Table(data, colWidths=[CONTENT_WIDTH * 0.22, CONTENT_WIDTH * 0.78])
    commands = [
        ("BOX", (0, 0), (-1, -1), 0.6, GRID),
        ("LINEBELOW", (0, 0), (-1, -2), 0.3, GRID),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    for index, (_, _, background) in enumerate(rows):
        if background is not None:
            commands.append(("BACKGROUND", (0, index), (-1, index), background))
    table.setStyle(TableStyle(commands))
    return table


def _origin_section(passport: PassportOut, animal: Animal) -> list:
    mother = animal.mother
    rows = [
        ["Мать", _animal_ref(mother.inv_number, mother.inzh, mother.name) if mother else "не указана",
         _d(mother.birth_date) if mother else "—", (mother.breed if mother else None)],
        ["Отец (бык)", _bull_ref(animal.father) if animal.father else "не указан", "—",
         animal.father.breed if animal.father else None],
    ]
    if mother is not None:
        grandmother = mother.mother
        rows.append([
            "Мать матери",
            _animal_ref(grandmother.inv_number, grandmother.inzh, grandmother.name) if grandmother else "не указана",
            _d(grandmother.birth_date) if grandmother else "—",
            grandmother.breed if grandmother else None,
        ])
        rows.append(["Отец матери", _bull_ref(mother.father) if mother.father else "не указан", "—",
                     mother.father.breed if mother.father else None])
    return _section(
        "Происхождение",
        _table(["Родство", "Животное", "Дата рождения", "Порода"], rows, [1.2, 3.6, 1.2, 1.4]),
    )


def _offspring_section(passport: PassportOut, animal: Animal) -> list:
    if not passport.offspring:
        return []
    rows = [
        [_animal_ref(o.inv_number, o.inzh, o.name), SEX.get(o.sex.value, o.sex.value), STATUS.get(o.status.value)]
        for o in passport.offspring
    ]
    return _section("Потомство", _table(["Животное", "Пол", "Статус"], rows, [4, 1.2, 1.4]))


def _vet_section(passport: PassportOut) -> list:
    rows = [
        [_d(v.date), v.event, v.product, v.batch, v.result, v.performed_by]
        for v in sorted(passport.vet_events, key=lambda v: v.date, reverse=True)
    ]
    return _section(
        "Вакцинации, обработки и исследования",
        _table(["Дата", "Мероприятие", "Препарат", "Серия", "Результат", "Исполнитель"],
               rows, [1.1, 2.2, 2.4, 0.9, 1.2, 1.3]),
    )


def _treatment_section(passport: PassportOut) -> list:
    rows = []
    for t in sorted(passport.treatments, key=lambda t: t.date, reverse=True):
        drug = ", ".join(x for x in (t.drug, t.dose, t.route) if x) or None
        course = f"{t.course_days} дн." if t.course_days else None
        rows.append([_d(t.date), t.diagnosis, drug, course, _d(t.milk_withdrawal_until), t.veterinarian])
    return _section(
        "Заболевания и лечение",
        _table(["Дата", "Диагноз", "Препарат, доза", "Курс", "Молоко не сдавать до", "Ветврач"],
               rows, [1.1, 2.0, 2.6, 0.8, 1.3, 1.3]),
    )


def _reproduction_section(passport: PassportOut) -> list:
    calvings = []
    for c in sorted(passport.calvings, key=lambda c: c.date, reverse=True):
        calf = _animal_ref(c.calf.inv_number, c.calf.inzh, c.calf.name) if c.calf else None
        sex = SEX.get(c.calf_sex.value) if c.calf_sex else None
        weight = f"{c.calf_weight_kg:g} кг" if c.calf_weight_kg else None
        calvings.append([_d(c.date), c.lactation_number, c.ease, ", ".join(x for x in (sex, weight) if x) or None, calf])
    inseminations = []
    for i in sorted(passport.inseminations, key=lambda i: i.date, reverse=True):
        bull = _bull_ref(i.bull) if i.bull else i.bull_raw
        semen = "сексированное" if i.sexed_semen else None
        result = ULTRASOUND.get(i.ultrasound_result.value) if i.ultrasound_result else "не внесён"
        inseminations.append([
            _d(i.date), ", ".join(x for x in (bull, semen) if x) or None, i.technician,
            i.detection_method, f"{_d(i.ultrasound_date)}: {result}" if i.ultrasound_date else result,
        ])
    if not calvings and not inseminations:
        return []
    parts: list = []
    if calvings:
        parts += _section(
            "Отёлы",
            _table(["Дата", "Лактация", "Течение", "Телёнок", "Регистрация телёнка"], calvings, [1.1, 0.8, 1.3, 1.4, 3.0]),
        )
    if inseminations:
        parts += _section(
            "Осеменения",
            _table(["Дата", "Бык, семя", "Техник", "Выявление охоты", "УЗИ на стельность"],
                   inseminations, [1.1, 3.0, 1.3, 1.3, 1.6]),
        )
    return parts


def _milk_section(passport: PassportOut) -> list:
    if not passport.lactations:
        return []
    rows = []
    in_herd = passport.animal.status.value == "in_herd"
    for index, lac in enumerate(passport.lactations):
        number = str(lac.number) if lac.number else "до учёта"
        ongoing = in_herd and lac.end_date is None and index == len(passport.lactations) - 1
        def fmt(value: float | None, digits: int) -> str | None:
            return f"{value:.{digits}f}" if value is not None else None

        rows.append([
            number, _d(lac.start_date), lac.tests_count, fmt(lac.avg_milk_kg, 1), fmt(lac.peak_milk_kg, 1),
            fmt(lac.avg_fat_pct, 2), fmt(lac.avg_protein_pct, 2), fmt(lac.avg_scc_thousand, 0),
            f"{fmt(lac.yield_305_kg, 0)} (идёт)" if ongoing and lac.yield_305_kg else fmt(lac.yield_305_kg, 0),
        ])
    return _section(
        "Продуктивность по лактациям (контрольные дойки)",
        _table(
            ["Лакт.", "Отёл", "Доек", "Удой, кг/сут", "Пик, кг", "Жир, %", "Белок, %", "Сомат., тыс.", "За 305 дн., кг"],
            rows, [0.8, 1.1, 0.6, 1.0, 0.8, 0.8, 0.8, 1.0, 1.1],
        ),
    )


def _movement_section(passport: PassportOut) -> list:
    rows = [
        [_d(m.date), m.from_group.name if m.from_group else None, m.to_group.name, m.reason]
        for m in sorted(passport.movements, key=lambda m: m.date, reverse=True)
    ]
    if not rows:
        return []
    return _section("Перемещения", _table(["Дата", "Откуда", "Куда", "Основание"], rows, [1.1, 2, 2, 2.4]))


def _issues_section(passport: PassportOut) -> list:
    if not passport.issues:
        return []
    rows = [["ошибка" if i.severity == "error" else "внимание", i.message] for i in passport.issues]
    return _section("Замечания по полноте данных", _table(["Важность", "Замечание"], rows, [1.2, 6]))


# ---------- Сборка ----------


def render(
    passport: PassportOut,
    animal: Animal,
    *,
    token: str,
    verify_url: str,
    issued_at: dt.datetime,
    issued_by: str,
) -> bytes:
    register_fonts()
    styles = _styles()
    buffer = io.BytesIO()
    a = passport.animal
    issued_local = issued_at.astimezone()

    def decorate(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont(FONT, 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, PAGE_HEIGHT - 10 * mm, settings.farm_name)
        canvas.drawRightString(
            PAGE_WIDTH - MARGIN, PAGE_HEIGHT - 10 * mm,
            f"Паспорт животного · ИНЖ {a.inzh or '—'} · инв. № {a.inv_number}",
        )
        canvas.setStrokeColor(GRID)
        canvas.line(MARGIN, 12 * mm, PAGE_WIDTH - MARGIN, 12 * mm)
        canvas.drawString(
            MARGIN, 8 * mm,
            f"Сформировано {issued_local:%d.%m.%Y %H:%M}, {issued_by} · данные на {_d(passport.as_of)}",
        )
        canvas.drawRightString(PAGE_WIDTH - MARGIN, 8 * mm, f"Стр. {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=15 * mm,
        bottomMargin=17 * mm,
        title=f"Паспорт животного {a.inzh or a.inv_number}",
        author=settings.farm_name,
        subject="Цифровой паспорт КРС",
    )
    story: list = []
    story += _header_block(passport, animal, verify_url, token)
    story += _origin_section(passport, animal)
    story += _offspring_section(passport, animal)
    story += _vet_section(passport)
    story += _treatment_section(passport)
    story += _reproduction_section(passport)
    story += _milk_section(passport)
    story += _movement_section(passport)
    story += _issues_section(passport)
    story += [
        Spacer(0, 6 * mm),
        Paragraph(
            "Документ сформирован системой «Цифровой паспорт КРС» по записям журналов хозяйства. "
            "Подлинность и актуальность проверяются по QR-коду на первой странице: страница проверки "
            "покажет, выдавался ли документ и вносились ли записи после его печати.",
            styles.small,
        ),
        Paragraph(escape(verify_url), styles.small),
    ]
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()
