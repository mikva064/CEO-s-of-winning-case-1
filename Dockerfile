# Демо-стенд «всё в одном» (Render, Hugging Face Spaces и любой хостинг с Docker):
# интерфейс и API в одном контейнере, один адрес. База собирается при сборке образа.
# Языковая модель — Google Gemini через OpenAI-совместимый API (ключ LLM_API_KEY — в секретах хостинга).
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

# Распознавание речи: small (~480 МБ памяти) или off — для бесплатных серверов с 512 МБ
ARG WHISPER_MODEL=small
RUN if [ "$WHISPER_MODEL" != "off" ]; then \
      python -c "from faster_whisper import WhisperModel; WhisperModel('$WHISPER_MODEL', device='cpu', compute_type='int8', download_root='models/whisper')"; \
    fi

# База демо-стенда: выгрузка кейса (deploy/data/case.xlsx или CASE_DATA_URL), иначе демо-стадо
ARG CASE_DATA_URL=https://huggingface.co/datasets/Mikva/kp-case-data/resolve/main/case.xlsx
RUN CASE_DATA_URL="$CASE_DATA_URL" sh deploy/build_db.sh

ENV FRONTEND_DIST=/app/static \
    WARM_CACHE=true \
    LLM_PROVIDER=openai \
    LLM_API_URL=https://generativelanguage.googleapis.com/v1beta/openai \
    LLM_MODEL=gemini-3.5-flash-lite \
    WHISPER_MODEL=$WHISPER_MODEL \
    WHISPER_DIR=/app/models/whisper \
    PORT=7860
EXPOSE 7860
CMD ["sh", "deploy/start.sh"]
