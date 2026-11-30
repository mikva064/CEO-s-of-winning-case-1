# Демо-стенд «всё в одном» (Hugging Face Spaces и любой хостинг с Docker):
# интерфейс, API и распознавание речи в одном контейнере, один адрес.
# Языковая модель — внешний OpenAI-совместимый API (LLM_PROVIDER=openai, LLM_API_KEY в секретах).
# Для пилота на ферме — docker-compose.yml (PostgreSQL, локальная модель).

FROM node:22-alpine AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# Интерфейс и API на одном адресе
ENV VITE_API_URL=/
RUN npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# Hugging Face запускает контейнер от пользователя с uid 1000
RUN useradd -m -u 1000 user
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user backend/app ./app
COPY --chown=user deploy ./deploy
COPY --chown=user --from=frontend /src/dist ./static
RUN chown user /app
USER user

# Модель распознавания речи скачивается при сборке, чтобы первая голосовая команда не ждала
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8', download_root='models/whisper')"

ENV DATABASE_URL=sqlite:///./data/passport.db \
    FRONTEND_DIST=/app/static \
    LLM_PROVIDER=openai \
    LLM_MODEL=moonshotai/kimi-k3.1-pro \
    WHISPER_DIR=/app/models/whisper \
    PORT=7860
EXPOSE 7860
CMD ["sh", "deploy/start.sh"]
