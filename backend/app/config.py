import datetime as dt

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки приложения. Читаются из переменных окружения или файла .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # SQLite для локальной разработки, PostgreSQL для пилота:
    # postgresql+psycopg://user:password@host:5432/passport
    database_url: str = "sqlite:///./passport.db"

    # Для пилота обязательно задать свой длинный случайный ключ в .env
    jwt_secret: str = "dev-only-secret-change-me-before-pilot-0000"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 12 * 60

    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    # «Сегодня» для отчётов и задач. Пусто — последняя дата событий в базе (не позже реальной даты).
    # Для демо на исторической выгрузке можно закрепить дату (AS_OF_DATE=2026-10-31), чтобы новая
    # запись не сдвигала все отчёты. На пилоте оставить пустым.
    as_of_date: dt.date | None = None

    # Группа, в которую попадает телёнок, зарегистрированный вместе с отёлом
    calves_group_name: str = "Телята до 3 мес"

    # Пароль демо-пользователей, которых создаёт `python -m app.seed`.
    demo_password: str = "demo1234"

    # PDF паспорта
    farm_name: str = "Молочный комплекс"
    # Адрес, по которому QR-код из PDF откроет страницу проверки. Для проверки с телефона
    # укажите адрес сервера в сети фермы, например http://192.168.1.10:8000
    public_base_url: str = "http://localhost:8000"
    # Шрифт с кириллицей (TTF). Если не задан — ищется DejaVu Sans / Arial / Liberation Sans
    pdf_font_path: str | None = None
    pdf_font_bold_path: str | None = None

    # ИИ-ассистент. ollama — локальная модель (данные фермы никуда не уходят);
    # openai — OpenAI-совместимый API (Google Gemini, NVIDIA и др.) для демо-стенда без видеокарты
    llm_provider: str = "ollama"
    llm_api_url: str = "https://integrate.api.nvidia.com/v1"
    llm_api_key: str | None = None
    ollama_url: str = "http://localhost:11434"
    llm_model: str = "qwen2.5:7b"
    llm_timeout_seconds: float = 120
    # Контекст модели в токенах: от него зависит, сколько видеопамяти занимает кэш.
    # Самый длинный диалог ассистента — около 2 400 токенов, 4096 хватает с запасом
    llm_context: int = 4096
    # Сколько держать модель в видеопамяти после последнего вопроса («0» — выгружать сразу).
    # После выгрузки первый ответ дольше примерно на 4 секунды
    llm_keep_alive: str = "5m"
    # Сколько слоёв модели держать на видеокарте (остальные — в обычной памяти, медленнее). Пусто — все
    llm_gpu_layers: int | None = None
    # Распознавание речи: faster-whisper (tiny/base/small/medium; off — выключено).
    # Модель скачивается при первом запуске
    whisper_model: str = "small"
    whisper_device: str = "cpu"  # cpu | cuda (для cuda нужны библиотеки CUDA 12 и cuDNN 9)
    whisper_dir: str = "./models/whisper"

    # Папка собранного интерфейса (frontend/dist). Если задана — сервер сам отдаёт интерфейс,
    # и всё приложение открывается по одному адресу (так работает демо-стенд)
    frontend_dist: str | None = None
    # Посчитать отчёты главных экранов сразу после запуска (демо-стенд на слабом сервере)
    warm_cache: bool = False


settings = Settings()
