"""Grok contract tests; no external network or real credentials."""
import json
import httpx
import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.config import Settings
from app.llm import router


@pytest.fixture
def settings(monkeypatch):
    cfg = Settings(_env_file=None, gemini_api_key="", openrouter_api_key="",
                   grok_enabled=False, xai_api_key="", default_llm_provider="gemini")
    monkeypatch.setattr(router, "get_settings", lambda: cfg)
    return cfg


def test_grok_is_disabled_by_default(settings, monkeypatch):
    monkeypatch.setattr(router, "ChatOpenAI", lambda **kw: pytest.fail("unexpected remote client"))
    assert router.list_provider_status()["grok_configured"] is False
    with pytest.raises(ValueError, match="GROK_ENABLED"):
        router.invoke_with_fallback([HumanMessage(content="test")], provider="grok")


def test_grok_key_alone_is_not_opt_in(settings):
    settings.xai_api_key = "test-key"
    assert not router.list_provider_status()["grok_configured"]
    with pytest.raises(ValueError, match="GROK_ENABLED"):
        router.build_chat_model(provider="grok")


def test_grok_is_never_a_default_fallback(settings, monkeypatch):
    settings.xai_api_key = "test-key"
    settings.grok_enabled = True
    attempts = []

    def fail(**kwargs):
        attempts.append(kwargs["provider"])
        raise RuntimeError("offline")

    monkeypatch.setattr(router, "build_chat_model", fail)
    with pytest.raises(RuntimeError, match="All LLM candidates failed"):
        router.invoke_with_fallback([HumanMessage(content="example")], provider="gemini")
    assert attempts and set(attempts) == {"gemini"}


def test_responses_payload_text_usage_and_no_header_leak(settings, monkeypatch):
    settings.grok_enabled = True
    settings.xai_api_key = "synthetic-not-a-real-key"
    settings.default_llm_provider = "grok"
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url == "https://api.grok.com/v1/responses"
        body = json.loads(request.content)
        assert body["model"] == "grok-4.7"
        assert body["store"] is False
        assert body["max_output_tokens"] == 4096
        assert body["reasoning"]["effort"] == "low"
        assert request.headers["Authorization"] == "Bearer synthetic-not-a-real-key"
        assert "synthetic-not-a-real-key" not in request.content.decode()
        assert "fake policy" in request.content.decode()
        return httpx.Response(200, json={
            "id": "resp_mock", "object": "response", "created_at": 0,
            "status": "completed", "model": "grok-4.7",
            "output": [{"id": "msg_mock", "role": "assistant", "status": "completed",
                        "type": "message", "content": [{"type": "output_text", "text": "answer", "annotations": []}]}],
            "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150,
                      "input_tokens_details": {"cached_tokens": 0},
                      "output_tokens_details": {"reasoning_tokens": 10}},
            "parallel_tool_calls": False, "tools": [], "tool_choice": "auto",
            "temperature": 0.2, "top_p": 1.0,
        })

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(router, "ChatOpenAI", lambda **kw: ChatOpenAI(http_client=client, **kw))
        res = router.invoke_with_fallback([SystemMessage(content="fake policy"), HumanMessage(content="question")])
    assert len(requests) == 1
    assert res.content == "answer"
    assert res.provider == "grok" and res.model == "grok-4.7"
    assert (res.prompt_tokens, res.completion_tokens) == (100, 50)
    assert res.estimated_cost_usd == pytest.approx(0.0005)
    status = router.list_provider_status()
    assert status["grok_configured"] and status["default_model"] == "grok-4.7"
    assert settings.xai_api_key not in str(status)


def test_grok_failures_do_not_fallback_or_leak_raw_errors(settings, monkeypatch):
    settings.grok_enabled = True
    settings.xai_api_key = "synthetic"
    settings.gemini_api_key = "test-gemini"
    attempts = []

    def fail(**kwargs):
        attempts.append(kwargs["provider"])
        raise RuntimeError("fake secret: synthetic")

    monkeypatch.setattr(router, "build_chat_model", fail)
    with pytest.raises(RuntimeError, match="no cross-provider fallback") as exc:
        router.invoke_with_fallback([HumanMessage(content="example")], provider="grok")
    assert "synthetic" not in str(exc.value)
    assert attempts == ["grok"]
