#!/bin/sh
# Запуск демо-стенда. Диск контейнера временный, поэтому база создаётся при каждом старте (~15 с).
#
# Данные:
#   deploy/data/case.xlsx в образе  — настоящая выгрузка фермы;
#   CASE_DATA_URL (+ HF_TOKEN)       — скачать выгрузку при старте (например, из закрытого датасета);
#   иначе                            — небольшое демо-стадо из app.seed.
set -e
cd /app
mkdir -p data

# Без заданного ключа — случайный на каждый запуск (после перезапуска нужно войти заново)
export JWT_SECRET="${JWT_SECRET:-$(python -c 'import secrets; print(secrets.token_hex(32))')}"
# Адрес для QR-кода в PDF: Hugging Face передаёт имя хоста в SPACE_HOST
if [ -z "$PUBLIC_BASE_URL" ] && [ -n "$SPACE_HOST" ]; then
  export PUBLIC_BASE_URL="https://$SPACE_HOST"
fi

CASE=deploy/data/case.xlsx
if [ ! -f "$CASE" ] && [ -n "$CASE_DATA_URL" ]; then
  CASE=data/case.xlsx
  python - "$CASE_DATA_URL" "$CASE" <<'PY'
import os, sys, httpx
token = os.environ.get("HF_TOKEN")
headers = {"Authorization": f"Bearer {token}"} if token else {}
with httpx.stream("GET", sys.argv[1], headers=headers, follow_redirects=True, timeout=120) as r:
    r.raise_for_status()
    with open(sys.argv[2], "wb") as f:
        for chunk in r.iter_bytes():
            f.write(chunk)
PY
fi

python -m app.seed --reset
if [ -f "$CASE" ]; then
  python -m app.importer "$CASE" --reset
  # Историческая выгрузка: «сегодня» для отчётов — дата последних данных
  export AS_OF_DATE="${AS_OF_DATE:-2026-10-31}"
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-7860}"
