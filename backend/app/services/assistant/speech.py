"""Распознавание речи на сервере фермы (faster-whisper). Звук никуда не отправляется.

Модель загружается один раз при первом запросе (или заранее: `python -m app.services.assistant.speech`).
"""

import io
import threading

from app.config import settings

# Подсказка модели: термины, которые она иначе распознаёт с ошибками
VOCABULARY = {
    "ru": "Корова, тёлка, нетель, удой, литров, осеменение, бык, УЗИ, стельная, яловая, отёл, тёлочка, бычок, "
    "мастит, эндометрит, сухостой, контрольная дойка, соматика, инвентарный номер.",
    "kk": "Сиыр, қашар, сауын, литр, ұрықтандыру, бұқа, УДЗ, буаз, қысыр, бұзаулау, мастит, инвентарлық нөмір.",
}

_model = None
_lock = threading.Lock()


class SpeechUnavailable(RuntimeError):
    pass


def _load():
    global _model
    with _lock:
        if _model is None:
            if not is_installed():
                raise SpeechUnavailable("распознавание речи выключено или не установлено")
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise SpeechUnavailable("faster-whisper не установлен") from exc
            compute = "int8" if settings.whisper_device == "cpu" else "float16"
            _model = WhisperModel(
                settings.whisper_model,
                device=settings.whisper_device,
                compute_type=compute,
                download_root=settings.whisper_dir,
            )
    return _model


def is_loaded() -> bool:
    return _model is not None


def is_installed() -> bool:
    if settings.whisper_model.lower() in {"", "off", "none"}:
        return False  # WHISPER_MODEL=off: сервер без памяти под модель (например, бесплатный хостинг)
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


MAX_PROMPT_CHARS = 450  # подсказка Whisper ограничена ~224 токенами


def build_prompt(language: str, terms: list[str]) -> str:
    """Общий словарь фермы + клички быков и препараты из базы: без них «Тайбурыл» слышится как «Тейбурилл»."""
    prompt = VOCABULARY.get(language, "")
    for term in terms:
        if not term or term in prompt:
            continue
        if len(prompt) + len(term) + 2 > MAX_PROMPT_CHARS:
            break
        prompt += f" {term},"
    return prompt.rstrip(",")


def transcribe(audio: bytes, language: str, terms: list[str] | None = None) -> tuple[str, float]:
    """Текст и длительность записи в секундах. Формат любой, который понимает ffmpeg (webm, ogg, wav, m4a)."""
    model = _load()
    segments, info = model.transcribe(
        io.BytesIO(audio),
        language=language,
        beam_size=5,
        vad_filter=True,
        initial_prompt=build_prompt(language, terms or []),
    )
    text = " ".join(segment.text.strip() for segment in segments).strip()
    return text, round(info.duration, 1)


if __name__ == "__main__":
    print("Загружаю модель", settings.whisper_model, "в", settings.whisper_dir)
    _load()
    print("Готово")
