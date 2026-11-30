"""ИИ-ассистент: отвечает на вопросы о стаде и готовит черновики записей по словам человека.

Цикл простой: модель видит вопрос и список инструментов, вызывает нужные, получает данные
из базы и отвечает. Все цифры берутся только из инструментов — модель не должна их выдумывать.
"""

import json
import re

from sqlalchemy.orm import Session

from app import i18n, schemas
from app.config import settings
from app.i18n import t
from app.models import User
from app.services.assistant import llm, numbers, tools

MAX_STEPS = 6

# Сообщение о событии: номер животного и слово-событие, без вопроса
_EVENT_WORDS = re.compile(
    r"стельн|стыльн|ялов|удой|литр|осемен|отел|отёл|лечим|лечение|мастит|перевел|перевели|вакцин|"
    r"сауын|буаз|қысыр|ұрықтандыр|бұзаула|емде",
    re.IGNORECASE,
)
# Модель пообещала действие, но не сделала его
_PROMISE = re.compile(r"вызов|функци|инструмент|сейчас (?:посмотрю|проверю|узнаю)|проверьте сводку", re.IGNORECASE)

_CLAIMS_DRAFT = re.compile(r"черновик\w*\s+(?:\w+\s+)?готов|жоба\w*\s+дайын", re.IGNORECASE)

NUDGE_EVENT = (
    "Это сообщение о событии для записи, а не вопрос. Подготовь черновик через draft_record "
    "для каждого животного и события из сообщения."
)
NUDGE_ACT = "Не описывай, что сделаешь, — сразу вызови нужный инструмент и ответь по его данным."


def _looks_like_event(message: str) -> bool:
    return "?" not in message and bool(re.search(r"\d{3,5}", message)) and bool(_EVENT_WORDS.search(message))


def _nudge(message: str, reply: str, used: list[str]) -> str | None:
    """Небольшая модель иногда отвечает вместо того, чтобы действовать. Один раз напоминаем."""
    if _looks_like_event(message) and "draft_record" not in used:
        return NUDGE_EVENT
    if not used and (not reply or _PROMISE.search(reply)):
        return NUDGE_ACT
    return None

SYSTEM_PROMPT = """Ты — помощник специалистов молочного комплекса в системе «Цифровой паспорт КРС».
Сегодня {today}. Данные в базе актуальны на {as_of}. Пользователь: {user_name}, роль — {role}.

Правила:
1. Все факты о животных и стаде бери ТОЛЬКО из инструментов. Ничего не выдумывай: ни номеров, ни цифр, ни дат.
   Если инструмент вернул ошибку или пусто — так и скажи.
2. Когда пользователь сообщает о событии («у 1001 удой 32», «осеменили 1205 быком Маверик», «1003 стельная»,
   «перевели 1450 в сухостой», «1008 мастит, лечим Мастиетом 3 дня») — вызови draft_record. Он НЕ сохраняет запись.
   Если draft_record вернул draft_ready — скажи, что черновик готов: проверить и нажать «Сохранить».
   Никогда не пиши, что запись сохранена. Не упоминай черновик, если draft_record не вызывался.
   Если draft_record вернул error — перескажи причину одной фразой и не предлагай сохранять.
3. Если в одном сообщении несколько событий — вызови draft_record для каждого.
4. Если для записи чего-то не хватает (номер коровы, удой, бык, диагноз) — коротко спроси.
5. Инвентарный номер — число, которое называет пользователь («тысяча один» = 1001).
   Литры молока считай килограммами. «1686 стельная», «1780 яловая» — это результат УЗИ, который сообщают
   для записи: draft_record с kind ultrasound, а не вопрос о корове.
   Текст получен распознаванием речи и может содержать ошибки в словах — понимай по смыслу.
   Номер часто диктуют по частям: «десять ноль три» или «10-03» — это 1003, «19-14» — это 1914.
6. Никогда не пиши «вызову функцию», «проверьте сводку», «сейчас посмотрю» — сразу вызывай нужный инструмент.
7. Отвечай коротко и по делу, как коллега на ферме: 1–4 предложения или короткий список. Без markdown-таблиц.
8. {language}"""

LANGUAGE_RULE = {
    "ru": "Отвечай по-русски.",
    "kk": "Отвечай на казахском языке (қазақ тілінде). Номера, коды быков и названия препаратов не переводи.",
}


def _system_prompt(ctx: tools.Context) -> str:
    return SYSTEM_PROMPT.format(
        today=f"{ctx.today:%d.%m.%Y}",
        as_of=f"{ctx.as_of:%d.%m.%Y}",
        user_name=ctx.user.full_name,
        role=t(f"role.{ctx.user.role.value}"),
        language=LANGUAGE_RULE[i18n.lang()],
    )


def _arguments(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


_TOOL_NAMES = "|".join(tools.HANDLERS)
_TEXT_CALL = re.compile(
    r'"name"\s*:\s*"(?P<json_name>' + _TOOL_NAMES + r')"\s*,\s*"arguments"\s*:\s*(?P<json_args>\{.*?\})'
    r"|\b(?P<name>" + _TOOL_NAMES + r")\b\s*(?P<args>\{.*?\})?",
    re.DOTALL,
)
_CALL_NOISE = re.compile(r"</?tool_call>|\b[A-Z_]*CALL\b|```\w*")


def _calls_from_text(content: str) -> list[dict]:
    """Небольшие модели иногда пишут вызов инструмента текстом («<tool_call>{...}» или «herd_summary {}»)
    вместо настоящего вызова. Если ответ — по сути только такой вызов, выполняем его."""
    text = (content or "").strip()
    if not text or len(text) > 600:
        return []
    calls, explicit = [], False
    for match in _TEXT_CALL.finditer(text):
        name = match.group("json_name") or match.group("name")
        raw = match.group("json_args") or match.group("args")
        explicit = explicit or raw is not None
        calls.append({"function": {"name": name, "arguments": _arguments(raw)}})
    if not calls:
        return []
    # Вызов с аргументами в фигурных скобках — точно вызов. Голое название инструмента — только если
    # кроме него в ответе почти ничего нет (иначе это обычный ответ, где название просто упомянуто)
    leftover = _CALL_NOISE.sub("", _TEXT_CALL.sub("", text))
    return calls if explicit or sum(ch.isalpha() for ch in leftover) < 15 else []


def ask(db: Session, user: User, message: str, history: list[schemas.ChatTurn]) -> schemas.AssistantReply:
    message = numbers.normalize(message)  # «10-03», «десять ноль три» → 1003
    ctx = tools.Context(db=db, user=user)
    messages: list[dict] = [{"role": "system", "content": _system_prompt(ctx)}]
    messages += [{"role": turn.role, "content": turn.content} for turn in history[-10:]]
    messages.append({"role": "user", "content": message})

    used: list[str] = []
    reply = ""
    nudged = False
    last_draft_error: str | None = None
    for _ in range(MAX_STEPS):
        answer = llm.chat(messages, tools.TOOLS)
        calls = answer.get("tool_calls") or _calls_from_text(answer.get("content") or "")
        if not calls:
            reply = (answer.get("content") or "").strip()
            nudge = None if nudged else _nudge(message, reply, used)
            if nudge:
                nudged = True
                messages.append({"role": "assistant", "content": reply})
                messages.append({"role": "user", "content": nudge})
                reply = ""
                continue
            break
        messages.append({"role": "assistant", "content": "", "tool_calls": calls})
        for call in calls:
            function = call.get("function", {})
            name = function.get("name", "")
            result = tools.execute(ctx, name, _arguments(function.get("arguments")))
            used.append(name)
            if name == "draft_record" and "error" in result:
                last_draft_error = result["error"]
            messages.append(
                {
                    "role": "tool",
                    "tool_name": name,
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                }
            )
    if not reply:
        reply = t("assistant.too_many_steps")
    # Интерфейс показывает текст как есть: «**жирный**» облачных моделей выглядел бы звёздочками
    reply = re.sub(r"\*\*(.+?)\*\*", r"\1", reply)
    if not ctx.drafts and _CLAIMS_DRAFT.search(reply):
        # Модель сказала «черновик готов», а черновика нет — говорим правду
        reply = last_draft_error or t("assistant.no_draft")

    return schemas.AssistantReply(
        reply=reply,
        drafts=ctx.drafts,
        animals=list(ctx.animals.values()),
        tools_used=used,
        model=settings.llm_model,
    )
