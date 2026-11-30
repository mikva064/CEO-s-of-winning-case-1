"""ИИ-ассистент. Настоящая модель в тестах не нужна: вместо Ollama — сценарий ответов."""

import json

import pytest

from app.services.assistant import llm
from tests.test_api import ago, find_animal


class ScriptedLLM:
    """Отвечает заранее заданными шагами и запоминает, что ему передали."""

    def __init__(self, *steps: dict):
        self.steps = list(steps)
        self.calls: list[list[dict]] = []

    def __call__(self, messages, tools):
        self.calls.append([dict(m) for m in messages])
        assert {t["function"]["name"] for t in tools} >= {"draft_record", "animal_info"}
        return self.steps.pop(0)


def tool_call(name: str, **arguments) -> dict:
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def text(content: str) -> dict:
    return {"role": "assistant", "content": content}


@pytest.fixture()
def fake_llm(monkeypatch):
    def install(*steps):
        scripted = ScriptedLLM(*steps)
        monkeypatch.setattr(llm, "chat", scripted)
        return scripted

    return install


def last_tool_result(scripted: ScriptedLLM) -> dict:
    return json.loads(scripted.calls[-1][-1]["content"])


def test_question_uses_real_data(client, login, fake_llm):
    scripted = fake_llm(tool_call("animal_info", inv_number="1001"), text("Зорька в дойном стаде."))
    response = client.post("/api/assistant/chat", json={"message": "что с коровой 1001?"}, headers=login("zootech"))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["reply"] == "Зорька в дойном стаде."
    assert data["tools_used"] == ["animal_info"]
    assert data["drafts"] == []
    assert [a["inv_number"] for a in data["animals"]] == [1001]

    info = last_tool_result(scripted)
    assert info["name"] == "Зорька"
    assert info["group"] == "Дойное стадо"
    assert info["last_milk_test"]["milk_kg"] is not None
    # В системной подсказке — роль и правило «не выдумывать»
    system = scripted.calls[0][0]["content"]
    assert "зоотехник" in system and "ТОЛЬКО из инструментов" in system


def test_milk_test_draft_is_not_saved(client, login, fake_llm):
    headers = login("operator")
    cow = find_animal(client, headers, 1001)
    before = client.get("/api/milk-tests", params={"animal_id": cow["id"]}, headers=headers).json()
    fake_llm(
        tool_call("draft_record", kind="milk_test", inv_number=1001, date=ago(1), milk_kg="32,5 л", scc_thousand=180),
        text("Черновик готов, проверьте и сохраните."),
    )
    data = client.post("/api/assistant/chat", json={"message": "1001 удой 32 с половиной"}, headers=headers).json()
    [draft] = data["drafts"]
    assert draft["kind"] == "milk_test"
    assert draft["method"] == "POST" and draft["endpoint"] == "/api/milk-tests"
    assert draft["payload"] == {"animal_id": cow["id"], "date": ago(1), "milk_kg": 32.5, "scc_thousand": 180.0}
    assert {"label": "Удой, кг", "value": "32.5"} in draft["fields"]

    # Ассистент ничего не записал
    after = client.get("/api/milk-tests", params={"animal_id": cow["id"]}, headers=headers).json()
    assert len(after) == len(before)
    # Человек нажал «Сохранить»: черновик принимается обычным эндпоинтом как есть
    saved = client.post(draft["endpoint"], json=draft["payload"], headers=headers)
    assert saved.status_code == 201, saved.text


def test_draft_respects_roles(client, login, fake_llm):
    scripted = fake_llm(
        tool_call("draft_record", kind="treatment", inv_number=1001, diagnosis="Мастит"),
        text("Лечение вносит ветврач."),
    )
    data = client.post("/api/assistant/chat", json={"message": "1001 мастит"}, headers=login("operator")).json()
    assert data["drafts"] == []
    error = last_tool_result(scripted)["error"]
    assert "ветврач" in error and "оператор" in error


def test_treatment_takes_withdrawal_from_history(client, login, fake_llm):
    vet = login("vet")
    cow = find_animal(client, vet, 1002)
    for days in (5, 5, 3):
        client.post(
            "/api/treatments",
            json={"animal_id": cow["id"], "date": ago(200 + days), "diagnosis": "Мастит", "drug": "Мастиет форте", "milk_withdrawal_days": days},
            headers=vet,
        )
    fake_llm(
        tool_call("draft_record", kind="treatment", inv_number=1002, diagnosis="Мастит", drug="мастиет форте", course_days=3),
        text("Готово"),
    )
    [draft] = client.post("/api/assistant/chat", json={"message": "1002 мастит"}, headers=vet).json()["drafts"]
    assert draft["payload"]["milk_withdrawal_days"] == 5
    assert draft["payload"]["veterinarian"]
    assert any("из прошлых записей" in w for w in draft["warnings"])


def test_insemination_draft_warns_about_related_bull(client, login, fake_llm):
    fake_llm(tool_call("draft_record", kind="insemination", inv_number=1003, date=ago(2), bull="200HO11873"), text("ok"))
    [draft] = client.post("/api/assistant/chat", json={"message": "осеменили 1003"}, headers=login("zootech")).json()["drafts"]
    assert draft["payload"]["bull_id"]
    assert any("инбридинг" in w for w in draft["warnings"])


def test_ultrasound_draft_patches_last_insemination(client, login, fake_llm):
    headers = login("zootech")
    cow = find_animal(client, headers, 1003)
    inseminations = client.get("/api/inseminations", params={"animal_id": cow["id"]}, headers=headers).json()
    latest = max(inseminations, key=lambda i: i["date"])
    fake_llm(tool_call("draft_record", kind="ultrasound", inv_number=1003, result="стельная"), text("ok"))
    [draft] = client.post("/api/assistant/chat", json={"message": "1003 стельная"}, headers=headers).json()["drafts"]
    assert draft["method"] == "PATCH"
    assert draft["endpoint"] == f"/api/inseminations/{latest['id']}"
    assert draft["payload"]["ultrasound_result"] == "pregnant"


def test_movement_by_group_name(client, login, fake_llm):
    scripted = fake_llm(
        tool_call("draft_record", kind="movement", inv_number=1001, group="сухост"),
        tool_call("draft_record", kind="movement", inv_number=1001, group="Луна"),
        text("ok"),
    )
    data = client.post("/api/assistant/chat", json={"message": "1001 в сухостой"}, headers=login("zootech")).json()
    [draft] = data["drafts"]
    assert "Сухост" in draft["fields"][-1]["value"]
    assert "не найдена" in last_tool_result(scripted)["error"]


def test_bad_input_becomes_a_message_for_the_model(client, login, fake_llm):
    scripted = fake_llm(
        tool_call("draft_record", kind="milk_test", inv_number=99999, milk_kg=30),
        tool_call("draft_record", kind="milk_test", inv_number=1001, date="позавчера", milk_kg=30),
        tool_call("draft_record", kind="milk_test", inv_number=1004, milk_kg=30),
        tool_call("herd_summary", unexpected="x"),
        tool_call("no_such_tool"),
        text("Не получилось."),
    )
    data = client.post("/api/assistant/chat", json={"message": "..."}, headers=login("operator")).json()
    assert data["drafts"] == []
    results = [json.loads(m["content"]) for m in scripted.calls[-1] if m["role"] == "tool"]
    assert "не найдено" in results[0]["error"]
    assert "дату" in results[1]["error"]
    assert results[2]["error"]  # 1004 — бычок, контрольная дойка невозможна
    assert results[3]["всего_голов_в_стаде"] > 0  # лишний аргумент отброшен
    assert "Нет такого инструмента" in results[4]["error"]


def test_step_limit(client, login, fake_llm):
    fake_llm(*[tool_call("herd_summary") for _ in range(10)])
    data = client.post("/api/assistant/chat", json={"message": "?"}, headers=login("manager")).json()
    assert "шагов" in data["reply"]


def test_history_and_kazakh(client, login, fake_llm):
    scripted = fake_llm(text("Жауап"))
    history = [{"role": "user", "content": "1001?"}, {"role": "assistant", "content": "Зорька"}]
    response = client.post("/api/assistant/chat?lang=kk", json={"message": "ал 1002?", "history": history}, headers=login("vet"))
    assert response.status_code == 200
    sent = scripted.calls[0]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
    assert "казахском" in sent[0]["content"]


def test_llm_down_is_503(client, login, monkeypatch):
    def down(*_args):
        raise llm.LLMUnavailable("connection refused")

    monkeypatch.setattr(llm, "chat", down)
    response = client.post("/api/assistant/chat", json={"message": "привет"}, headers=login("manager"))
    assert response.status_code == 503
    assert "Ollama" in response.json()["detail"]


def test_assistant_requires_login(client):
    assert client.post("/api/assistant/chat", json={"message": "привет"}).status_code == 401


def test_status(client, login, monkeypatch):
    monkeypatch.setattr(llm, "status", lambda: (True, False))
    data = client.get("/api/assistant/status", headers=login("operator")).json()
    assert data["llm_ready"] is False and data["model_installed"] is False
    assert data["model"]


def test_tool_call_written_as_text_is_executed(client, login, fake_llm):
    fake_llm(text("DCALL herd_summary {}"), text("В стаде 8 голов."))
    data = client.post("/api/assistant/chat", json={"message": "сколько голов?"}, headers=login("manager")).json()
    assert data["tools_used"] == ["herd_summary"]
    assert data["reply"] == "В стаде 8 голов."


# ---------- Голосовой ввод: неточно расслышанные названия и «ответ вместо действия» ----------


def test_bull_heard_with_errors_is_matched(client, login, fake_llm):
    # В демо-данных бык Maverick (200HO11873); голосом звучит «маверик», распознаётся с ошибкой
    fake_llm(tool_call("draft_record", kind="insemination", inv_number=1002, date=ago(2), bull="Маверик"), text("ok"))
    [draft] = client.post("/api/assistant/chat", json={"message": "осеменили 1002"}, headers=login("zootech")).json()["drafts"]
    assert draft["payload"].get("bull_id")
    assert any("понят как" in w for w in draft["warnings"])


def test_unknown_bull_is_not_guessed(client, login, fake_llm):
    fake_llm(tool_call("draft_record", kind="insemination", inv_number=1002, date=ago(2), bull="Ракета"), text("ok"))
    [draft] = client.post("/api/assistant/chat", json={"message": "осеменили 1002"}, headers=login("zootech")).json()["drafts"]
    assert draft["payload"]["bull_raw"] == "Ракета"


def test_drug_heard_with_errors_gets_journal_name_and_withdrawal(client, login, fake_llm):
    vet = login("vet")
    cow = find_animal(client, vet, 1002)
    client.post(
        "/api/treatments",
        json={"animal_id": cow["id"], "date": ago(300), "diagnosis": "Мастит", "drug": "Мастиет форте", "milk_withdrawal_days": 5},
        headers=vet,
    )
    fake_llm(tool_call("draft_record", kind="treatment", inv_number=1002, diagnosis="мастит", drug="масте и тфорте", course_days=3), text("ok"))
    [draft] = client.post("/api/assistant/chat", json={"message": "1002 мастит"}, headers=vet).json()["drafts"]
    assert draft["payload"]["drug"] == "Мастиет форте"
    assert draft["payload"]["milk_withdrawal_days"] == 5
    assert any("понят как «Мастиет форте»" in w for w in draft["warnings"])


def test_event_answered_without_draft_gets_one_nudge(client, login, fake_llm):
    scripted = fake_llm(
        tool_call("animal_info", inv_number=1003),
        text("1003 Ласточка стельная."),  # ответила, а черновик не сделала
        tool_call("draft_record", kind="ultrasound", inv_number=1003, result="стельная"),
        text("Черновик готов."),
    )
    data = client.post("/api/assistant/chat", json={"message": "1003 стельная"}, headers=login("zootech")).json()
    assert [d["kind"] for d in data["drafts"]] == ["ultrasound"]
    assert data["reply"] == "Черновик готов."
    assert any(m["role"] == "user" and "draft_record" in m["content"] for m in scripted.calls[-1])


def test_promise_without_action_gets_one_nudge(client, login, fake_llm):
    fake_llm(text("Проверьте сводку по стаду. Я вызову соответствующую функцию."), tool_call("herd_summary"), text("Стельных: 2."))
    data = client.post("/api/assistant/chat", json={"message": "Сколько стыльных коров?"}, headers=login("manager")).json()
    assert data["tools_used"] == ["herd_summary"]
    assert data["reply"] == "Стельных: 2."


def test_no_nudge_for_small_talk(client, login, fake_llm):
    scripted = fake_llm(text("Здравствуйте! Чем помочь?"))
    data = client.post("/api/assistant/chat", json={"message": "Привет"}, headers=login("operator")).json()
    assert data["reply"] == "Здравствуйте! Чем помочь?"
    assert len(scripted.calls) == 1


def test_speech_prompt_contains_farm_names(client):
    from app.db import SessionLocal
    from app.services.assistant import speech, tools

    with SessionLocal() as db:
        terms = tools.vocabulary(db)
    assert "Maverick" in terms
    prompt = speech.build_prompt("ru", terms)
    assert "Maverick" in prompt and prompt.startswith("Корова")
    assert len(speech.build_prompt("ru", ["очень длинное название препарата"] * 200)) <= speech.MAX_PROMPT_CHARS


# ---------- Номер коровы, продиктованный по частям ----------


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("Корова 10-03, стельная", "Корова 1003, стельная"),
        ("10, 0, 1, удой 32 литра", "1001, удой 32 литра"),
        ("1.008, Удой 29", "1008, Удой 29"),
        ("19-14, мастит", "1914, мастит"),
        ("корова 10 0 3 стельная", "корова 1003 стельная"),
        ("1-0-0-3 яловая", "1003 яловая"),
        ("десять ноль три стельная", "1003 стельная"),
        ("один ноль ноль восемь, удой двадцать девять", "1008, удой двадцать девять"),
        ("он нөл үш буаз", "1003 буаз"),
        # не номера — не трогаем
        ("удой 28,5", "удой 28,5"),
        ("удой 28, 5", "удой 28, 5"),
        ("удой 28.5 литра", "удой 28.5 литра"),
        ("курс 3 дня, ожидание 5 дней", "курс 3 дня, ожидание 5 дней"),
        ("Корова тысяча один, удой тридцать два литра", "Корова тысяча один, удой тридцать два литра"),
        ("осеменение 24.09.2026", "осеменение 24.09.2026"),
        ("1686, стельная", "1686, стельная"),
    ],
)
def test_dictated_numbers(heard, expected):
    from app.services.assistant.numbers import normalize

    assert normalize(heard) == expected


def test_assistant_gets_joined_number(client, login, fake_llm):
    scripted = fake_llm(tool_call("draft_record", kind="ultrasound", inv_number=1003, result="стельная"), text("ok"))
    client.post("/api/assistant/chat", json={"message": "Корова 10-03, стельная"}, headers=login("zootech"))
    assert scripted.calls[0][-1]["content"] == "Корова 1003, стельная"


def test_missing_kind_is_inferred(client, login, fake_llm):
    fake_llm(tool_call("draft_record", inv_number=1002, diagnosis="Мастит", drug="Окситоцин", course_days=3), text("Черновик готов."))
    data = client.post("/api/assistant/chat", json={"message": "1002 мастит"}, headers=login("vet")).json()
    assert [d["kind"] for d in data["drafts"]] == ["treatment"]


def test_false_draft_claim_is_replaced_by_the_reason(client, login, fake_llm):
    fake_llm(tool_call("draft_record", kind="milk_test", inv_number=99999, milk_kg=30), text("Черновик готов: проверьте и нажмите «Сохранить»."))
    data = client.post("/api/assistant/chat", json={"message": "99999 удой 30"}, headers=login("operator")).json()
    assert data["drafts"] == []
    assert "не найдено" in data["reply"]
    assert "готов" not in data["reply"]


def test_diagnosis_given_as_note(client, login, fake_llm):
    """«1914, мастит, лечим Мастиетом» — облачная модель положила диагноз в примечание."""
    fake_llm(
        tool_call("draft_record", kind="treatment", inv_number=1002, note="Мастит", drug="Мастиет форте", course_days=3),
        text("Черновик готов, **проверьте**."),
    )
    body = client.post("/api/assistant/chat", json={"message": "1002 мастит, лечим мастиет форте"}, headers=login("vet")).json()
    [draft] = body["drafts"]
    assert draft["payload"]["diagnosis"] == "Мастит"
    assert body["reply"] == "Черновик готов, проверьте."
