"""Демо-стенд: модель через OpenAI-совместимый API (NVIDIA) и интерфейс с того же адреса."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import settings
from app.main import serve_frontend
from app.services.assistant import llm


class FakeResponse:
    def __init__(self, data: dict, status_code: int = 200):
        self.status_code = status_code
        self._data = data
        self.text = json.dumps(data)

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code != 200:
            import httpx

            raise httpx.HTTPStatusError("error", request=None, response=None)


@pytest.fixture()
def api_provider(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "meta/llama-3.3-70b-instruct")


def completion(content: str = "", calls: list[dict] | None = None) -> dict:
    message = {"role": "assistant", "content": content or None}
    if calls:
        message["tool_calls"] = calls
    return {"choices": [{"message": message}]}


def test_openai_format_round_trip(client, login, api_provider, monkeypatch):
    """Вызов инструмента приходит с id и аргументами строкой; ответ инструмента должен ссылаться на этот id."""
    sent: list[dict] = []
    replies = [
        completion(calls=[{"id": "abc", "type": "function", "function": {"name": "animal_info", "arguments": '{"inv_number": "1001"}'}}]),
        completion("У коровы 1001 всё в порядке."),
    ]

    def fake_post(url, json, headers, timeout):
        assert url == "https://integrate.api.nvidia.com/v1/chat/completions"
        assert headers == {"Authorization": "Bearer test-key"}
        sent.append(json)
        return FakeResponse(replies.pop(0))

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    response = client.post("/api/assistant/chat", json={"message": "что с коровой 1001?"}, headers=login("zootech"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reply"] == "У коровы 1001 всё в порядке."
    assert body["tools_used"] == ["animal_info"]

    second = sent[1]["messages"]
    assistant = next(m for m in second if m.get("tool_calls"))
    assert assistant["tool_calls"][0]["id"] == "abc"
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"inv_number": "1001"}
    tool = next(m for m in second if m["role"] == "tool")
    assert tool["tool_call_id"] == "abc"
    assert "1001" in tool["content"]
    assert set(tool) == {"role", "tool_call_id", "content"}


def test_several_calls_get_their_own_ids():
    messages = [
        {"role": "user", "content": "1001 и 1002 стельные"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "draft_record", "arguments": {"inv_number": "1001"}}},
            {"function": {"name": "draft_record", "arguments": {"inv_number": "1002"}}},
        ]},
        {"role": "tool", "tool_name": "draft_record", "content": "{}"},
        {"role": "tool", "tool_name": "draft_record", "content": "{}"},
    ]
    converted = llm._to_openai(messages)
    ids = [call["id"] for call in converted[1]["tool_calls"]]
    assert len(set(ids)) == 2
    assert [m["tool_call_id"] for m in converted[2:]] == ids


def test_api_error_is_503(client, login, api_provider, monkeypatch):
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: FakeResponse({"detail": "Unauthorized"}, 401))
    response = client.post("/api/assistant/chat", json={"message": "сколько коров?"}, headers=login("zootech"))
    assert response.status_code == 503


def test_missing_key_is_reported(client, login, api_provider, monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", None)
    body = client.get("/api/assistant/status", headers=login("zootech")).json()
    assert body["provider"] == "openai"
    assert body["llm_ready"] is False


def test_status_checks_model_list(client, login, api_provider, monkeypatch):
    models = {"data": [{"id": "meta/llama-3.3-70b-instruct"}, {"id": "other"}]}
    monkeypatch.setattr(llm.httpx, "get", lambda *a, **k: FakeResponse(models))
    body = client.get("/api/assistant/status", headers=login("zootech")).json()
    assert body["llm_ready"] is True
    monkeypatch.setattr(settings, "llm_model", "no/such-model")
    assert client.get("/api/assistant/status", headers=login("zootech")).json()["llm_ready"] is False


@pytest.fixture()
def dist():
    # tmp_path на этой машине бывает недоступен — папка рядом с тестами
    folder = Path(__file__).parent / "_dist"
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>app</html>", encoding="utf-8")
    (folder / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (folder / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def test_frontend_is_served_with_the_api(dist):
    application = FastAPI()

    @application.get("/api/health")
    def health():
        return {"status": "ok"}

    serve_frontend(application, dist)
    web = TestClient(application)
    assert web.get("/").text == "<html>app</html>"
    assert web.get("/a/1001").text == "<html>app</html>"  # маршрут интерфейса
    assert web.get("/assets/app.js").text == "console.log(1)"
    assert web.get("/favicon.svg").text == "<svg/>"
    assert web.get("/api/health").json() == {"status": "ok"}
    assert web.get("/api/nothing").status_code == 404  # неизвестный API — не страница интерфейса
    assert web.get("/../../app/main.py").text == "<html>app</html>"


def test_speech_can_be_switched_off(client, login, monkeypatch):
    """Бесплатный сервер с 512 МБ: распознавание речи выключено, интерфейс прячет микрофон."""
    monkeypatch.setattr(settings, "whisper_model", "off")
    assert client.get("/api/assistant/status", headers=login("zootech")).json()["speech_ready"] is False
    response = client.post(
        "/api/assistant/transcribe", files={"audio": ("a.webm", b"x" * 100, "audio/webm")}, headers=login("zootech")
    )
    assert response.status_code == 503


def test_reports_are_cached_until_the_next_record(client, login, monkeypatch):
    """Тяжёлые отчёты считаются один раз; новая запись сбрасывает кэш."""
    from app.services import herd as herd_service
    from app.services.cache import cached

    calls = []
    original = herd_service.milk_withdrawal.__wrapped__

    def counting(db, as_of):
        calls.append(as_of)
        return original(db, as_of)

    monkeypatch.setattr(herd_service, "milk_withdrawal", cached(counting))
    vet = login("vet")
    first = client.get("/api/herd/milk-withdrawal", headers=vet).json()
    second = client.get("/api/herd/milk-withdrawal", headers=vet).json()
    assert first == second and len(calls) == 1

    cow = client.get("/api/animals?q=1002", headers=vet).json()["items"][0]
    as_of = client.get("/api/herd/summary", headers=vet).json()["as_of"]
    created = client.post(
        "/api/treatments",
        json={"animal_id": cow["id"], "date": as_of, "diagnosis": "Мастит", "drug": "Мастиет форте", "milk_withdrawal_days": 5},
        headers=vet,
    )
    assert created.status_code == 201, created.text
    third = client.get("/api/herd/milk-withdrawal", headers=vet).json()
    assert len(calls) == 2
    assert 1002 in [item["animal"]["inv_number"] for item in third]


def test_warm_up_fills_the_cache(client):
    from app.services import cache, warmup

    cache.clear()
    warmup.warm_up()
    assert len(cache._store) >= 20  # 11 отчётов × 2 языка
