from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile, status

from app import i18n
from app.config import settings
from app.i18n import t
from app.schemas import AssistantReply, AssistantRequest, AssistantStatus, Transcript
from app.security import CurrentUser, DbSession
from app.services.assistant import agent, llm, numbers, speech, tools

router = APIRouter(prefix="/assistant", tags=["ИИ-ассистент"])

MAX_AUDIO_BYTES = 10 * 1024 * 1024


@router.get("/status", response_model=AssistantStatus, summary="Готова ли модель и распознавание речи")
def assistant_status(_user: CurrentUser):
    running, installed = llm.status()
    return AssistantStatus(
        llm_ready=running and installed,
        provider=settings.llm_provider,
        model=settings.llm_model,
        model_installed=installed,
        speech_ready=speech.is_installed(),
        speech_model=settings.whisper_model,
    )


@router.post("/chat", response_model=AssistantReply, summary="Вопрос ассистенту или событие словами")
def chat(request: AssistantRequest, db: DbSession, user: CurrentUser):
    """Отвечает на вопросы о стаде и готовит **черновики** записей. Ничего не сохраняет:
    черновик сохраняется обычным эндпоинтом журнала после проверки человеком."""
    try:
        return agent.ask(db, user, request.message, request.history)
    except llm.LLMUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, t("err.assistant_unavailable")) from exc


@router.post("/transcribe", response_model=Transcript, summary="Распознать речь (голосовой ввод)")
async def transcribe(db: DbSession, _user: CurrentUser, audio: Annotated[UploadFile, File(description="Запись с микрофона: webm, ogg, wav, m4a")]):
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, t("err.file_too_large", mb=10))
    language = i18n.lang()
    try:
        from starlette.concurrency import run_in_threadpool

        text, seconds = await run_in_threadpool(speech.transcribe, data, language, tools.vocabulary(db))
    except speech.SpeechUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, t("err.speech_unavailable")) from exc
    if not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("err.audio_empty"))
    return Transcript(text=numbers.normalize(text), language=language, seconds=seconds)
