"""Проверка распечатанного паспорта по QR-коду — без входа в систему.

Её открывает ветинспектор или покупатель телефоном. Показываем только то, что нужно
для сверки с документом и биркой: идентификацию, статус и актуальность документа.
История лечения, осеменений и т. п. наружу не отдаётся.

Язык страницы берётся из настроек телефона (Accept-Language), переключатель — ссылки RU / ҚАЗ.
"""

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.config import settings
from app.i18n import lang, t
from app.schemas import PassportCheck
from app.security import DbSession
from app.services import passport as passport_service
from app.services import passport_token

api_router = APIRouter(prefix="/public", tags=["Проверка паспорта (без входа)"])
page_router = APIRouter(include_in_schema=False)


def check_token(db, token: str) -> PassportCheck:
    parsed = passport_token.read(token)
    if parsed is None:
        return PassportCheck(valid=False, farm_name=settings.farm_name, message=t("verify.invalid"))
    animal = passport_service.load_animal(db, parsed.animal_id)
    if animal is None:
        return PassportCheck(
            valid=False,
            farm_name=settings.farm_name,
            issued_at=parsed.issued_at,
            message=t("verify.animal_missing"),
        )
    current = passport_service.build_passport(db, animal)
    changed = passport_token.content_digest(current) != parsed.digest
    disposal = animal.disposal
    return PassportCheck(
        valid=True,
        message=t("verify.changed") if changed else t("verify.ok"),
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
    shown = escape(str(value)) if value not in (None, "") else "—"
    return f"<tr><th>{escape(label)}</th><td>{shown}</td></tr>"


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
        status = t(f"status.{check.status.value}") if check.status else None
        if check.disposal_date:
            kind = t(f"disposal.{check.disposal_kind.value}").lower() if check.disposal_kind else ""
            status = t("verify.disposed", kind=kind, date=f"{check.disposal_date:%d.%m.%Y}")
        rows = "".join([
            _row(t("field.inzh"), check.inzh),
            _row(t("field.inv_number"), check.inv_number),
            _row(t("field.name"), check.name),
            _row(t("field.sex"), t(f"sex.{check.sex.value}") if check.sex else None),
            _row(t("field.breed"), check.breed),
            _row(t("field.birth_date"), f"{check.birth_date:%d.%m.%Y}" if check.birth_date else None),
            _row(t("verify.status_now"), status),
            _row(t("verify.issued"), f"{check.issued_at.astimezone():%d.%m.%Y %H:%M}" if check.issued_at else None),
        ])
        rows = f"<table>{rows}</table><p class='hint'>{escape(t('verify.hint'))}</p>"

    current = lang()
    switch = " · ".join(
        f"<b>{label}</b>" if code == current else f"<a href='?lang={code}'>{label}</a>"
        for code, label in (("ru", "RU"), ("kk", "ҚАЗ"))
    )

    html = f"""<!doctype html>
<html lang="{current}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(t("verify.title"))}</title>
<style>
  :root {{ color-scheme: light dark; --ok:#1f7a4a; --warn:#b86e00; --bad:#b3261e; }}
  body {{ font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; margin: 0;
         padding: 24px 16px; max-width: 560px; margin-inline: auto; line-height: 1.45; }}
  .top {{ display: flex; justify-content: space-between; gap: 12px; font-size: 14px; opacity: .75; }}
  .top a {{ color: inherit; }}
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
  <div class="top"><span>{escape(check.farm_name)} · {escape(t("app.name"))}</span><span>{switch}</span></div>
  <h1>{escape(t("verify.title"))}</h1>
  <div class="verdict"><div class="icon">{icon}</div><div>{escape(check.message)}</div></div>
  {rows}
</body></html>"""
    return HTMLResponse(html, status_code=200 if check.valid else 404)
