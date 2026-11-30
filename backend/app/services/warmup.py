"""Прогрев кэша отчётов при запуске демо-стенда (WARM_CACHE=true).

На бесплатном сервере сводка по стаду считается 10–20 секунд. Чтобы первый открывший экран
не ждал, отчёты главных экранов считаются в фоне сразу после запуска — на обоих языках.
Аргументы совпадают с тем, как их вызывает API, иначе кэш не совпадёт.
"""

import logging
import threading
import time

from app import i18n
from app.db import SessionLocal
from app.services import analytics, breeding, herd
from app.services.herd_logic import data_as_of

logger = logging.getLogger("app")


def warm_up() -> None:
    started = time.monotonic()
    for lang in ("ru", "kk"):
        token = i18n.set_lang(lang)
        try:
            with SessionLocal() as db:
                as_of = data_as_of(db)
                herd.summary(db, as_of)
                herd.milk_trend(db, as_of, None)
                herd.milk_withdrawal(db, as_of)
                herd.tasks(db, as_of, 14)
                herd.tasks(db, as_of, 30)
                herd._incomplete_items(db, as_of, None, None, False)
                analytics.overview(db, as_of)
                analytics.mastitis_risk(db, as_of)
                analytics.repeat_breeders(db, as_of, 3)
                breeding.plan(db, as_of)
        except Exception:
            logger.exception("Прогрев кэша не удался")
            return
        finally:
            i18n.reset(token)
    logger.info("Кэш отчётов прогрет за %.0f с", time.monotonic() - started)


def start_in_background() -> None:
    threading.Thread(target=warm_up, name="warm-up", daemon=True).start()
