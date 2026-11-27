"""Проверка распечатанного паспорта по QR-коду — без входа в систему.

Её открывает ветинспектор или покупатель телефоном. Показываем только то, что нужно
для сверки с документом и биркой: идентификацию, статус и актуальность документа.
История лечения, осеменений и т. п. наружу не отдаётся.
"""

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.config import settings
from app.schemas import PassportCheck
from app.security import DbSession
from app.services import passport as passport_service
from app.services import passport_token

api_router = APIRouter(prefix="/public", tags=["Проверка паспорта (без входа)"])
page_router = APIRouter(include_in_schema=False)

_SEX = {"female": "женский", "male": "мужской"}
_STATUS = {"in_herd": "в стаде", "sold": "продано", "culled": "выбраковано", "dead": "пало", "disposed": "выбыло"}
_DISPOSAL = {"sale": "продажа", "cull": "выбраковка", "death": "падёж"}


def check_token(db, token: str) -> PassportCheck:
    parsed = passport_token.read(token)
    if parsed is None:
        return PassportCheck(
            valid=False,
            farm_name=settings.farm_name,
            message="Код не прошёл проверку: документ выдан не этой системой или изменён.",
        )
    animal = passport_service.load_animal(db, parsed.animal_id)
    if animal is None:
        return PassportCheck(
            valid=False,
            farm_name=settings.farm_name,
            issued_at=parsed.issued_at,
            message="Животное из документа больше не числится в реестре хозяйства.",
        )
    current = passport_service.build_passport(db, animal)
    changed = passport_token.content_digest(current) != parsed.digest
    message = (
        "Документ подлинный. После его выдачи в паспорт вносились записи — "
        "актуальную версию запросите у хозяйства."
        if changed
        else "Документ подлинный и актуален: записи после выдачи не вносились."
    )
    disposal = animal.disposal
    return PassportCheck(
        valid=True,
        message=message,
        farm_name=settings.farm_name,
        issued_at=parsed.issued_at,
        data_changed=changed,
        inzh=animal.inzh,
        inv_number=animal.inv_number,
        name=animal.name,
        sex=animal.sex,
        breed=animal.breed,
        birth_date=animal.birth_date,
        status=animal.status,
        disposal_date=disposal.date if disposal else None,
        disposal_kind=disposal.kind if disposal else None,
    )


@api_router.get("/passport/{token}", response_model=PassportCheck, summary="Проверить паспорт по коду из QR")
def passport_check(token: str, db: DbSession):
    return check_token(db, token)


def _row(label: str, value) -> str:
    return f"<tr><th>{escape(label)}</th><td>{escape(str(value)) if value not in (None, '') else '—'}</td></tr>"


@page_router.get("/verify/{token}", response_class=HTMLResponse)
def verify_page(token: str, db: DbSession):
    check = check_token(db, token)
    if not check.valid:
        tone, icon = "bad", "✕"
    elif check.data_changed:
        tone, icon = "warn", "!"
    else:
        tone, icon = "ok", "✓"

    rows = ""
    if check.valid:
        status = _STATUS.get(check.status.value, check.status.value) if check.status else None
        if check.disposal_date:
            kind = _DISPOSAL.get(check.disposal_kind.value, "") if check.disposal_kind else ""
            status = f"выбыло: {kind} {check.disposal_date:%d.%m.%Y}".strip()
        rows = "".join([
            _row("ИНЖ", check.inzh),
            _row("Инвентарный №", check.inv_number),
            _row("Кличка", check.name),
            _row("Пол", _SEX.get(check.sex.value) if check.sex else None),
            _row("Порода", check.breed),
            _row("Дата рождения", f"{check.birth_date:%d.%m.%Y}" if check.birth_date else None),
            _row("Статус сейчас", status),
            _row("Документ выдан", f"{check.issued_at.astimezone():%d.%m.%Y %H:%M}" if check.issued_at else None),
        ])
        rows = f"<table>{rows}</table><p class='hint'>Сверьте ИНЖ с биркой животного.</p>"

    html = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Проверка паспорта животного</title>
<style>
  :root {{ color-scheme: light dark; --ok:#1f7a4a; --warn:#b86e00; --bad:#b3261e; }}
  body {{ font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; margin: 0;
         padding: 24px 16px; max-width: 560px; margin-inline: auto; line-height: 1.45; }}
  .farm {{ font-size: 14px; opacity: .7; }}
  h1 {{ font-size: 22px; margin: 4px 0 16px; }}
  .verdict {{ display: flex; gap: 12px; align-items: flex-start; padding: 14px 16px;
             border-radius: 12px; border: 2px solid var(--{tone}); }}
  .icon {{ flex: none; width: 32px; height: 32px; border-radius: 50%; background: var(--{tone});
          color: #fff; display: grid; place-items: center; font-weight: 700; font-size: 18px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 18px; font-size: 16px; }}
  th, td {{ text-align: left; padding: 8px 4px; border-bottom: 1px solid color-mix(in srgb, currentColor 15%, transparent); }}
  th {{ font-weight: 500; opacity: .7; width: 45%; }}
  .hint {{ font-size: 14px; opacity: .7; }}
</style></head>
<body>
  <div class="farm">{escape(check.farm_name)} · Цифровой паспорт КРС</div>
  <h1>Проверка паспорта животного</h1>
  <div class="verdict"><div class="icon">{icon}</div><div>{escape(check.message)}</div></div>
  {rows}
</body></html>"""
    return HTMLResponse(html, status_code=200 if check.valid else 404)
