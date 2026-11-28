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
from app.services.assistant import llm, tools

MAX_STEPS = 6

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
   Литры молока считай килограммами. «Стельная» — ultrasound с result «стельная».
6. Отвечай коротко и по делу, как коллега на ферме: 1–4 предложения или короткий список. Без markdown-таблиц.
7. {language}"""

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
    ctx = tools.Context(db=db, user=user)
    messages: list[dict] = [{"role": "system", "content": _system_prompt(ctx)}]
    messages += [{"role": turn.role, "content": turn.content} for turn in history[-10:]]
    messages.append({"role": "user", "content": message})

    used: list[str] = []
    reply = ""
    for _ in range(MAX_STEPS):
        answer = llm.chat(messages, tools.TOOLS)
        calls = answer.get("tool_calls") or _calls_from_text(answer.get("content") or "")
        if not calls:
            reply = (answer.get("content") or "").strip()
            break
        messages.append({"role": "assistant", "content": "", "tool_calls": calls})
        for call in calls:
            function = call.get("function", {})
            name = function.get("name", "")
            result = tools.execute(ctx, name, _arguments(function.get("arguments")))
            used.append(name)
            messages.append(
                {
                    "role": "tool",
                    "tool_name": name,
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                }
            )
    if not reply:
        reply = t("assistant.too_many_steps")

    return schemas.AssistantReply(
        reply=reply,
        drafts=ctx.drafts,
        animals=list(ctx.animals.values()),
        tools_used=used,
        model=settings.llm_model,
    )
