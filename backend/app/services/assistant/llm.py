"""Клиент языковой модели.

Два варианта (LLM_PROVIDER):
- ``ollama`` — локальная модель на сервере фермы (https://ollama.com): вопросы и данные стада
  никуда не уходят. Вариант для пилота.
- ``openai`` — любой OpenAI-совместимый API: Google Gemini (так работает демо-стенд), NVIDIA и др.
  Нужен для демо-стенда без видеокарты; вопросы и данные из ответов инструментов уходят провайдеру.

Агент работает с сообщениями в формате Ollama; перевод в формат OpenAI и обратно — здесь.
"""

import json
import time

import httpx

from app.config import settings


class LLMUnavailable(RuntimeError):
    """Модель не запущена, не скачана, ключ не задан или ответ не пришёл вовремя."""


def _uses_api() -> bool:
    return settings.llm_provider == "openai"


def _options() -> dict:
    options = {"temperature": 0.1, "num_ctx": settings.llm_context}
    if settings.llm_gpu_layers is not None:
        options["num_gpu"] = settings.llm_gpu_layers
    return options


def _headers() -> dict:
    if not settings.llm_api_key:
        raise LLMUnavailable("LLM_API_KEY не задан")
    return {"Authorization": f"Bearer {settings.llm_api_key}"}


def _to_openai(messages: list[dict]) -> list[dict]:
    """Ollama → OpenAI: у вызовов инструментов появляются id, аргументы — строкой JSON,
    а каждый ответ инструмента ссылается на свой вызов (агент добавляет ответы по порядку вызовов)."""
    result: list[dict] = []
    pending: list[str] = []
    for index, message in enumerate(messages):
        if message["role"] == "assistant" and message.get("tool_calls"):
            calls = []
            for number, call in enumerate(message["tool_calls"]):
                function = call.get("function", {})
                arguments = function.get("arguments", {})
                call_id = call.get("id") or f"call_{index}_{number}"
                converted = {
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": function.get("name", ""),
                        "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False),
                    },
                }
                if call.get("extra_content"):
                    # Gemini: «подпись» рассуждения нужно вернуть вместе с вызовом, иначе запрос отклоняется
                    converted["extra_content"] = call["extra_content"]
                calls.append(converted)
            pending = [call["id"] for call in calls]
            result.append({"role": "assistant", "content": message.get("content") or None, "tool_calls": calls})
        elif message["role"] == "tool":
            call_id = pending.pop(0) if pending else f"call_{index}"
            result.append({"role": "tool", "tool_call_id": call_id, "content": message["content"]})
        else:
            result.append({"role": message["role"], "content": message.get("content") or ""})
    return result


def _from_openai(message: dict) -> dict:
    """OpenAI → Ollama: агенту нужны content и tool_calls с function.name / function.arguments."""
    calls = [
        {key: call[key] for key in ("id", "function", "extra_content") if call.get(key)}
        for call in message.get("tool_calls") or []
        if call.get("function", {}).get("name")
    ]
    answer = {"role": "assistant", "content": message.get("content") or ""}
    if calls:
        answer["tool_calls"] = calls
    return answer


RETRY_STATUSES = {429, 500, 502, 503}  # облачные API временно перегружены — пробуем ещё раз
RETRY_DELAYS = (1.5, 4.0)


def _post(url: str, payload: dict, headers: dict | None = None) -> dict:
    for delay in (*RETRY_DELAYS, None):
        try:
            response = httpx.post(url, json=payload, headers=headers, timeout=settings.llm_timeout_seconds)
        except httpx.HTTPError as exc:
            raise LLMUnavailable(str(exc)) from exc
        if response.status_code not in RETRY_STATUSES or delay is None:
            break
        time.sleep(delay)
    if response.status_code != 200:
        raise LLMUnavailable(f"{response.status_code}: {response.text[:200]}")
    return response.json()


def chat(messages: list[dict], tools: list[dict]) -> dict:
    """Один шаг диалога. Возвращает сообщение модели: {"role", "content", "tool_calls"?}."""
    # Низкая температура: ассистенту нужны точные номера и цифры, а не фантазия
    if _uses_api():
        data = _post(
            f"{settings.llm_api_url.rstrip('/')}/chat/completions",
            {
                "model": settings.llm_model,
                "messages": _to_openai(messages),
                **({"tools": tools} if tools else {}),
                "temperature": 0.1,
                "max_tokens": 1024,
            },
            _headers(),
        )
        try:
            return _from_openai(data["choices"][0]["message"])
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMUnavailable(f"неожиданный ответ: {str(data)[:200]}") from exc
    data = _post(
        f"{settings.ollama_url.rstrip('/')}/api/chat",
        {
            "model": settings.llm_model,
            "messages": messages,
            "tools": tools,
            "stream": False,
            "keep_alive": settings.llm_keep_alive,
            "options": _options(),
        },
    )
    return data["message"]


def status() -> tuple[bool, bool]:
    """(сервис модели отвечает, нужная модель доступна)."""
    if _uses_api():
        if not settings.llm_api_key:
            return False, False
        try:
            response = httpx.get(f"{settings.llm_api_url.rstrip('/')}/models", headers=_headers(), timeout=5)
            response.raise_for_status()
        except httpx.HTTPError:
            return False, False
        # Gemini называет модели «models/gemini-…», остальные — без префикса
        ids = {m.get("id", "").removeprefix("models/") for m in response.json().get("data", [])}
        return True, not ids or settings.llm_model.removeprefix("models/") in ids
    try:
        response = httpx.get(f"{settings.ollama_url.rstrip('/')}/api/tags", timeout=3)
        response.raise_for_status()
    except httpx.HTTPError:
        return False, False
    names = {m.get("name", "") for m in response.json().get("models", [])}
    wanted = settings.llm_model if ":" in settings.llm_model else f"{settings.llm_model}:latest"
    return True, wanted in names
