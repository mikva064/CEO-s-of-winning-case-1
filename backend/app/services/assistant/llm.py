"""Клиент локальной языковой модели (Ollama, https://ollama.com).

Модель работает на сервере фермы: вопросы и данные стада никуда не отправляются.
"""

import httpx

from app.config import settings


class LLMUnavailable(RuntimeError):
    """Ollama не запущена, модель не скачана или не ответила вовремя."""


def _options() -> dict:
    options = {"temperature": 0.1, "num_ctx": settings.llm_context}
    if settings.llm_gpu_layers is not None:
        options["num_gpu"] = settings.llm_gpu_layers
    return options


def chat(messages: list[dict], tools: list[dict]) -> dict:
    """Один шаг диалога. Возвращает сообщение модели: {"role", "content", "tool_calls"?}."""
    try:
        response = httpx.post(
            f"{settings.ollama_url.rstrip('/')}/api/chat",
            json={
                "model": settings.llm_model,
                "messages": messages,
                "tools": tools,
                "stream": False,
                "keep_alive": settings.llm_keep_alive,
                # Низкая температура: ассистенту нужны точные номера и цифры, а не фантазия
                "options": _options(),
            },
            timeout=settings.llm_timeout_seconds,
        )
    except httpx.HTTPError as exc:
        raise LLMUnavailable(str(exc)) from exc
    if response.status_code != 200:
        raise LLMUnavailable(f"{response.status_code}: {response.text[:200]}")
    return response.json()["message"]


def status() -> tuple[bool, bool]:
    """(Ollama отвечает, нужная модель скачана)."""
    try:
        response = httpx.get(f"{settings.ollama_url.rstrip('/')}/api/tags", timeout=3)
        response.raise_for_status()
    except httpx.HTTPError:
        return False, False
    names = {m.get("name", "") for m in response.json().get("models", [])}
    wanted = settings.llm_model if ":" in settings.llm_model else f"{settings.llm_model}:latest"
    return True, wanted in names
