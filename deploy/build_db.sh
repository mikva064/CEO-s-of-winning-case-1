#!/bin/sh
# Сборка базы демо-стенда (при сборке образа, на быстрой машине сборки, а не на слабом сервере).
# Данные: deploy/data/case.xlsx, иначе файл по адресу CASE_DATA_URL, иначе демо-стадо из app.seed.
# Результат: data/base.db (+ data/case — отметка, что это настоящая выгрузка).
set -e
cd "${APP_DIR:-/app}"
mkdir -p data
export DATABASE_URL=sqlite:///./data/base.db

CASE=deploy/data/case.xlsx
if [ ! -f "$CASE" ] && [ -n "$CASE_DATA_URL" ]; then
  CASE=data/case.xlsx
  python - "$CASE_DATA_URL" "$CASE" <<'PY'
import sys, httpx
with httpx.stream("GET", sys.argv[1], follow_redirects=True, timeout=120) as r:
    r.raise_for_status()
    with open(sys.argv[2], "wb") as f:
        for chunk in r.iter_bytes():
            f.write(chunk)
PY
fi

python -m app.seed --reset
if [ -f "$CASE" ]; then
  python -m app.importer "$CASE" --reset
  touch data/case
fi
rm -f data/case.xlsx
