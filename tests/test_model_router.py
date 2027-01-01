"""Adapter contract, server-side allowlist and endpoint isolation."""

from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

from app.config import get_settings
from app.llm import router


@pytest.fixture
def settings():
    cfg = get_settings()
    cfg.llm_factory = "tests.test_model_router:factory"
    cfg.llm_model = "internal:small"
    cfg.llm_fallback_models = "internal:medium, internal:medium"
    return cfg


def factory(*, model, temperature, timeout):
    def invoke(messages, config):
        if model == "internal:small":
            raise RuntimeError("secret error")
        return SimpleNamespace(
            content=[{"type": "reasoning", "text": "hidden"}, {"type": "text", "text": "Visible "}, "answer"]
        )

    return SimpleNamespace(invoke=invoke)


def test_factory_fallback_and_content_blocks(settings):
    result = router.invoke_with_fallback([HumanMessage(content="Help")], provider="configured")
    assert result.model == "internal:medium"
    assert result.content == "Visible answer"
    assert result.prompt_tokens == result.completion_tokens == 0


def test_failure_does_not_leak_provider_exception(settings, caplog):
    settings.llm_fallback_models = ""
    with pytest.raises(RuntimeError, match="did not return") as error:
        router.invoke_with_fallback([], provider="configured")
    assert "secret error" not in str(error.value) + caplog.text


@pytest.mark.parametrize(
    "provider,model", [("local", "remote"), ("unknown", None), ("configured", "unlisted")]
)
def test_unconfigured_model_rejected(settings, provider, model):
    with pytest.raises(ValueError):
        router.validate_provider_selection(provider, model)


def test_local_remains_default_and_server_details_are_private(settings):
    settings.llm_api_key = "private-key"
    status = router.list_provider_status()
    assert status["default_provider"] == "local"
    assert [m["model"] for m in status["models"]] == ["extractive", "internal:small", "internal:medium"]
    assert "private-key" not in str(status) and settings.llm_factory not in str(status)
