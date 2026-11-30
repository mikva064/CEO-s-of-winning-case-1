#!/bin/sh
# Запуск демо-стенда. Каждый запуск начинается с чистой копии базы, собранной при сборке образа
# (deploy/build_db.sh): записи, внесённые проверяющими, после перезапуска пропадают.
set -e
cd "${APP_DIR:-/app}"
mkdir -p data
[ -f data/base.db ] || sh deploy/build_db.sh
cp data/base.db data/passport.db
export DATABASE_URL=sqlite:///./data/passport.db

# Без заданного ключа — случайный на каждый запуск (после перезапуска нужно войти заново)
export JWT_SECRET="${JWT_SECRET:-$(python -c 'import secrets; print(secrets.token_hex(32))')}"
# Адрес для QR-кода в PDF: хостинги передают свой адрес (Render — RENDER_EXTERNAL_URL, Hugging Face — SPACE_HOST)
if [ -z "$PUBLIC_BASE_URL" ]; then
  if [ -n "$RENDER_EXTERNAL_URL" ]; then export PUBLIC_BASE_URL="$RENDER_EXTERNAL_URL"
  elif [ -n "$SPACE_HOST" ]; then export PUBLIC_BASE_URL="https://$SPACE_HOST"; fi
fi
# Историческая выгрузка: «сегодня» для отчётов — дата последних данных
if [ -f data/case ]; then export AS_OF_DATE="${AS_OF_DATE:-2026-10-31}"; fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-7860}"
