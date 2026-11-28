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
from app.i18n import count, t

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

REPRO_STATES = ("pregnant", "open", "awaiting_check", "not_inseminated")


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
        "No TTF font with Cyrillic/Kazakh glyphs found for PDF. Install DejaVu Sans "
        "(apt install fonts-dejavu-core) or set PDF_FONT_PATH in .env"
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
        parts.append(count(years, "year"))
    parts.append(t("pdf.months", n=months))
    return " ".join(parts)


def _animal_ref(inv: int | None, inzh: str | None, name: str | None) -> str:
    parts = [t("pdf.inv", inv=inv) if inv else None, inzh, f"«{name}»" if name else None]
    return ", ".join(p for p in parts if p) or "—"


def _bull_ref(bull) -> str:
    if bull is None:
        return "—"
    name = f"«{bull.name}»" if bull.name else None
    return ", ".join(p for p in (bull.code, name, bull.breed) if p)


def _table(headers: list[str], rows: list[list], widths: list[float]):
    styles = _styles()
    if not rows:
        return _p(t("pdf.no_records"), styles.label)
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
    name = f"«{a.name}»" if a.name else t("pdf.no_name")
    qr_size = 34 * mm
    left_width = CONTENT_WIDTH - qr_size - 6 * mm

    identity = _key_values(
        [
            (t("field.inzh"), a.inzh or t("pdf.not_assigned")),
            (t("field.inv_number"), str(a.inv_number)),
            (t("field.name"), a.name or "—"),
            (t("field.sex"), t(f"sex.{a.sex.value}")),
            (t("field.breed"), a.breed or "—"),
            (t("field.birth_date"), t("pdf.birth_with_age", date=_d(a.birth_date), age=_age(a.birth_date, passport.as_of))),
            (t("field.origin"), a.origin or "—"),
            (t("field.origin_number"), a.origin_country_number or "—"),
            (t("field.arrival_date"), _d(a.arrival_date)),
            (t("field.group"), a.group.name if a.group else "—"),
        ],
        left_width,
    )
    qr_block = Table(
        [
            [_qr(verify_url, qr_size)],
            [Paragraph(escape(t("pdf.qr_hint")).replace("\n", "<br/>"), styles.small)],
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
        Paragraph(escape(t("pdf.title")), styles.title),
        Paragraph(escape(t("pdf.subtitle", inv=a.inv_number, name=name)), styles.subtitle),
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
        text = f"{t(f'disposal.{d.kind.value}').lower()} {_d(d.date)}"
        if d.reason:
            text += f", {d.reason}"
        if d.act_number:
            text += " " + t("pdf.act", number=d.act_number)
        rows.append((t("field.status"), t("pdf.disposed", text=text), WARN_BG))
    else:
        rows.append((t("field.status"), t(f"status.{a.status.value}"), OK_BG))
    if passport.repro_state in REPRO_STATES:
        text = t(f"repro.{passport.repro_state}")
        if passport.expected_calving_date:
            text += ", " + t("pdf.expected_calving", date=_d(passport.expected_calving_date))
        rows.append((t("pdf.reproduction"), text, None))
    if passport.milk_withdrawal_until:
        rows.append((
            t("pdf.milk"),
            t("pdf.milk_withdrawal", date=_d(passport.milk_withdrawal_until)),
            ALERT_BG,
        ))
    if passport.issues:
        rows.append((t("pdf.completeness"), t("pdf.issues_count", n=len(passport.issues)), WARN_BG))
    else:
        rows.append((t("pdf.completeness"), t("pdf.no_issues"), None))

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
        [t("pdf.rel.mother"), _animal_ref(mother.inv_number, mother.inzh, mother.name) if mother else t("common.not_specified"),
         _d(mother.birth_date) if mother else "—", (mother.breed if mother else None)],
        [t("pdf.rel.father"), _bull_ref(animal.father) if animal.father else t("common.not_specified"), "—",
         animal.father.breed if animal.father else None],
    ]
    if mother is not None:
        grandmother = mother.mother
        rows.append([
            t("pdf.rel.dam_dam"),
            _animal_ref(grandmother.inv_number, grandmother.inzh, grandmother.name) if grandmother else t("common.not_specified"),
            _d(grandmother.birth_date) if grandmother else "—",
            grandmother.breed if grandmother else None,
        ])
        rows.append([t("pdf.rel.dam_sire"), _bull_ref(mother.father) if mother.father else t("common.not_specified"), "—",
                     mother.father.breed if mother.father else None])
    return _section(
        t("pdf.section.origin"),
        _table([t("pdf.col.relation"), t("pdf.col.animal"), t("field.birth_date"), t("field.breed")], rows, [1.2, 3.6, 1.2, 1.4]),
    )


def _offspring_section(passport: PassportOut, animal: Animal) -> list:
    if not passport.offspring:
        return []
    rows = [
        [_animal_ref(o.inv_number, o.inzh, o.name), t(f"sex.{o.sex.value}"), t(f"status.{o.status.value}")]
        for o in passport.offspring
    ]
    return _section(
        t("pdf.section.offspring"),
        _table([t("pdf.col.animal"), t("field.sex"), t("field.status")], rows, [4, 1.2, 1.4]),
    )


def _vet_section(passport: PassportOut) -> list:
    rows = [
        [_d(v.date), v.event, v.product, v.batch, v.result, v.performed_by]
        for v in sorted(passport.vet_events, key=lambda v: v.date, reverse=True)
    ]
    return _section(
        t("pdf.section.vet"),
        _table([t("pdf.col.date"), t("pdf.col.event"), t("pdf.col.product"), t("pdf.col.batch"),
                t("pdf.col.result"), t("pdf.col.performer")],
               rows, [1.1, 2.2, 2.4, 0.9, 1.2, 1.3]),
    )


def _treatment_section(passport: PassportOut) -> list:
    rows = []
    for tr in sorted(passport.treatments, key=lambda tr: tr.date, reverse=True):
        drug = ", ".join(x for x in (tr.drug, tr.dose, tr.route) if x) or None
        course = t("pdf.days_short", n=tr.course_days) if tr.course_days else None
        rows.append([_d(tr.date), tr.diagnosis, drug, course, _d(tr.milk_withdrawal_until), tr.veterinarian])
    return _section(
        t("pdf.section.treatments"),
        _table([t("pdf.col.date"), t("pdf.col.diagnosis"), t("pdf.col.drug"), t("pdf.col.course"),
                t("pdf.col.withdrawal"), t("pdf.col.vet")],
               rows, [1.1, 2.0, 2.6, 0.8, 1.3, 1.3]),
    )


def _reproduction_section(passport: PassportOut) -> list:
    calvings = []
    for c in sorted(passport.calvings, key=lambda c: c.date, reverse=True):
        calf = _animal_ref(c.calf.inv_number, c.calf.inzh, c.calf.name) if c.calf else None
        sex = t(f"sex.{c.calf_sex.value}") if c.calf_sex else None
        weight = t("pdf.kg", n=f"{c.calf_weight_kg:g}") if c.calf_weight_kg else None
        calvings.append([_d(c.date), c.lactation_number, c.ease, ", ".join(x for x in (sex, weight) if x) or None, calf])
    inseminations = []
    for i in sorted(passport.inseminations, key=lambda i: i.date, reverse=True):
        bull = _bull_ref(i.bull) if i.bull else i.bull_raw
        semen = t("semen.sexed").lower() if i.sexed_semen else None
        result = t(f"us.{i.ultrasound_result.value}") if i.ultrasound_result else t("us.missing")
        inseminations.append([
            _d(i.date), ", ".join(x for x in (bull, semen) if x) or None, i.technician,
            i.detection_method, f"{_d(i.ultrasound_date)}: {result}" if i.ultrasound_date else result,
        ])
    if not calvings and not inseminations:
        return []
    parts: list = []
    if calvings:
        parts += _section(
            t("pdf.section.calvings"),
            _table([t("pdf.col.date"), t("pdf.col.lactation"), t("pdf.col.ease"), t("pdf.col.calf"),
                    t("pdf.col.calf_reg")], calvings, [1.1, 0.8, 1.3, 1.4, 3.0]),
        )
    if inseminations:
        parts += _section(
            t("pdf.section.inseminations"),
            _table([t("pdf.col.date"), t("pdf.col.bull_semen"), t("pdf.col.technician"), t("pdf.col.heat"),
                    t("pdf.col.ultrasound")],
                   inseminations, [1.1, 3.0, 1.3, 1.3, 1.6]),
        )
    return parts


def _milk_section(passport: PassportOut) -> list:
    if not passport.lactations:
        return []
    rows = []
    in_herd = passport.animal.status.value == "in_herd"
    for index, lac in enumerate(passport.lactations):
        number = str(lac.number) if lac.number else t("pdf.before_records")
        ongoing = in_herd and lac.end_date is None and index == len(passport.lactations) - 1
        def fmt(value: float | None, digits: int) -> str | None:
            return f"{value:.{digits}f}" if value is not None else None

        rows.append([
            number, _d(lac.start_date), lac.tests_count, fmt(lac.avg_milk_kg, 1), fmt(lac.peak_milk_kg, 1),
            fmt(lac.avg_fat_pct, 2), fmt(lac.avg_protein_pct, 2), fmt(lac.avg_scc_thousand, 0),
            f"{fmt(lac.yield_305_kg, 0)} ({t('pdf.ongoing')})" if ongoing and lac.yield_305_kg else fmt(lac.yield_305_kg, 0),
        ])
    return _section(
        t("pdf.section.milk"),
        _table(
            [t(f"pdf.col.milk.{k}") for k in ("lact", "calving", "tests", "milk", "peak", "fat", "protein", "scc", "y305")],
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
    return _section(
        t("pdf.section.movements"),
        _table([t("pdf.col.date"), t("pdf.col.from"), t("pdf.col.to"), t("pdf.col.reason")], rows, [1.1, 2, 2, 2.4]),
    )


def _issues_section(passport: PassportOut) -> list:
    if not passport.issues:
        return []
    rows = [[t(f"severity.{i.severity}"), i.message] for i in passport.issues]
    return _section(t("pdf.section.issues"), _table([t("pdf.col.severity"), t("pdf.col.issue")], rows, [1.2, 6]))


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
            t("pdf.header", inzh=a.inzh or "—", inv=a.inv_number),
        )
        canvas.setStrokeColor(GRID)
        canvas.line(MARGIN, 12 * mm, PAGE_WIDTH - MARGIN, 12 * mm)
        canvas.drawString(
            MARGIN, 8 * mm,
            t("pdf.footer", issued=f"{issued_local:%d.%m.%Y %H:%M}", by=issued_by, as_of=_d(passport.as_of)),
        )
        canvas.drawRightString(PAGE_WIDTH - MARGIN, 8 * mm, t("pdf.page", n=doc.page))
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=15 * mm,
        bottomMargin=17 * mm,
        title=f"{t('pdf.title')} {a.inzh or a.inv_number}",
        author=settings.farm_name,
        subject=t("app.name"),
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
            escape(t("pdf.disclaimer")),
            styles.small,
        ),
        Paragraph(escape(verify_url), styles.small),
    ]
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()
