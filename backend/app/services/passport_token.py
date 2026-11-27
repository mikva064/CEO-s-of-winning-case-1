"""Код проверки подлинности выданного паспорта (QR-код в PDF).

Токен короткий, чтобы QR легко читался с бумаги:
`<id животного>.<время выдачи, hex>.<отпечаток данных>.<подпись>`.

* Подпись (HMAC-SHA256 от секрета сервера) не даёт подделать токен.
* Отпечаток данных — хэш содержимого паспорта на момент выдачи:
  при проверке видно, добавлялись ли записи после печати.
"""

import base64
import datetime as dt
import hashlib
import hmac
import json
import re
from dataclasses import dataclass

from app.config import settings
from app.schemas import PassportOut

_DIGEST_HEX = 12
_SIGNATURE_BYTES = 12
_TOKEN_RE = re.compile(r"(\d+)\.([0-9a-f]+)\.([0-9a-f]{%d})\.([A-Za-z0-9_-]+)" % _DIGEST_HEX)
_VERIFY_PATH = "/verify/"

# Что входит в отпечаток: записи о животном, но не то, что зависит от даты расчёта
_HASHED_FIELDS = {
    "animal", "mother", "father", "offspring", "lactations", "inseminations",
    "calvings", "treatments", "vet_events", "movements", "disposal",
}


@dataclass(frozen=True)
class PassportToken:
    animal_id: int
    issued_at: dt.datetime
    digest: str


def _key() -> bytes:
    # Отдельный ключ, производный от секрета: токен паспорта нельзя использовать для входа
    return hashlib.sha256(f"{settings.jwt_secret}:passport-pdf".encode()).digest()


def _sign(payload: str) -> str:
    mac = hmac.new(_key(), payload.encode(), hashlib.sha256).digest()[:_SIGNATURE_BYTES]
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def content_digest(passport: PassportOut) -> str:
    data = passport.model_dump(mode="json", include=_HASHED_FIELDS)
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:_DIGEST_HEX]


def issue(animal_id: int, digest: str, issued_at: dt.datetime | None = None) -> str:
    issued_at = issued_at or dt.datetime.now(dt.UTC)
    payload = f"{animal_id}.{int(issued_at.timestamp()):x}.{digest}"
    return f"{payload}.{_sign(payload)}"


def read(token: str) -> PassportToken | None:
    match = _TOKEN_RE.fullmatch(token.strip())
    if not match:
        return None
    animal_id, issued_hex, digest, signature = match.groups()
    payload = f"{animal_id}.{issued_hex}.{digest}"
    if not hmac.compare_digest(_sign(payload), signature):
        return None
    issued_at = dt.datetime.fromtimestamp(int(issued_hex, 16), dt.UTC)
    return PassportToken(int(animal_id), issued_at, digest)


def find_in_text(text: str) -> PassportToken | None:
    """Токен из текста QR-кода (ссылки на страницу проверки) или из самого токена."""
    candidate = text.strip()
    if _VERIFY_PATH in candidate:
        candidate = candidate.split(_VERIFY_PATH, 1)[1].split("?", 1)[0].split("#", 1)[0].strip("/")
    return read(candidate)


def verify_url(token: str) -> str:
    return f"{settings.public_base_url.rstrip('/')}{_VERIFY_PATH}{token}"
