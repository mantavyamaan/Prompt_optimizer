import httpx
import pytest
from fastapi.testclient import TestClient

from optimizer import serve
from optimizer.backends import MockLLM, ModelUnavailable

PROVIDER = {"base_url": "https://api.example.com/v1", "model": "some-model", "api_key": "key"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(serve, "BACKEND", MockLLM())
    return TestClient(serve.app)


def test_browser_ui_and_model_endpoint_are_available(client):
    home = client.get("/")
    assert home.status_code == 200
    assert "Prompt Optimizer" in home.text
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/polish.css").status_code == 200
    answer = client.post("/query", json={"text": "Extract a JSON record from this note"})
    assert answer.status_code == 200
    assert answer.json()["trace_id"].startswith("trace_")
    history = client.get("/traces")
    assert history.status_code == 200
    assert "traces" in history.json()


def test_the_answer_says_how_many_parts_the_prompt_has(client, monkeypatch):
    class Architect(MockLLM):
        async def generate(self, *args, **kwargs):
            return "Copy-ready prompt\n```\n# Role\nYou are a cook.\n# Objective\nPlan a dinner.\n```"

    monkeypatch.setattr(serve, "BACKEND", Architect())
    answer = client.post("/query", json={"text": "dinner"}).json()
    assert (answer["parts_found"], answer["parts"]) == (2, 8)


def http_error(status):
    request = httpx.Request("POST", "https://api.example.com")
    cause = httpx.HTTPStatusError("refused", request=request, response=httpx.Response(status, request=request))
    error = ModelUnavailable("refused")
    error.__cause__ = cause
    return error


@pytest.mark.parametrize("status,own,text", [
    (401, True, "didn't accept the API key"),
    (404, True, "doesn't know the model some-model"),
    (404, False, "ollama pull some-model"),
    (429, True, "limit is reached"),
    (500, True, "HTTP 500"),
])
def test_a_failure_names_its_cause(status, own, text):
    assert text in serve.failure_message(http_error(status), own, "some-model")


def test_a_session_provider_is_used_and_may_have_no_key(client, monkeypatch):
    used = []

    class Provider:
        def __init__(self, base_url, model, api_key):
            self.model_tag = model
            used.append((base_url, model, api_key))

        async def generate(self, *args, **kwargs):
            return "answer"

        async def close(self):
            used.append("closed")

    monkeypatch.setattr(serve, "HTTPBackend", Provider)
    answer = client.post("/query", json={"text": "idea", "provider": {**PROVIDER, "api_key": " "}}).json()
    assert (answer["source"], answer["backend"]) == ("api_key", "some-model")
    assert used == [(PROVIDER["base_url"], "some-model", "x"), "closed"]


def test_health_names_the_real_mode(client, monkeypatch):
    assert client.get("/health").json()["mode"] == "ollama"
    monkeypatch.setenv("OPTIMIZER_BACKEND", "http")
    assert client.get("/health").json()["mode"] == "http"
