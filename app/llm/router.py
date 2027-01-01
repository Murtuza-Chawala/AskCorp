"""One model boundary for the supervisor, specialist agents and evaluation judge."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI

from app.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class LLMCallResult:
    content: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float


def list_provider_status() -> dict[str, Any]:
    settings = get_settings()
    return {
        "default_provider": settings.effective_provider,
        "default_model": settings.default_model_for(settings.effective_provider),
        "models": [
            {"provider": "local", "model": "extractive", "label": "Local search"},
            *(
                {"provider": "configured", "model": name, "label": name}
                for name in settings.configured_models
            ),
        ],
    }


def validate_provider_selection(provider: str | None = None, model: str | None = None) -> None:
    settings = get_settings()
    chosen = (provider or settings.effective_provider).strip().lower()
    if chosen == "local" and model in (None, "", "extractive"):
        return
    if chosen == "configured" and (model or settings.llm_model.strip()) in settings.configured_models:
        return
    raise ValueError("This model is not configured. Choose an available model or local search.")


def build_chat_model(model: str, temperature: float = 0.2, timeout: int = 30) -> BaseChatModel:
    """Only server settings can select the endpoint or Python factory."""
    validate_provider_selection("configured", model)
    settings = get_settings()
    if settings.llm_factory.strip():
        module, name = settings.llm_factory.strip().split(":", 1)
        factory = getattr(import_module(module), name)
        return factory(model=model, temperature=temperature, timeout=timeout)
    return ChatOpenAI(
        model=model,
        base_url=settings.llm_base_url.strip(),
        api_key=settings.llm_api_key.strip() or "no-key",
        temperature=temperature,
        timeout=timeout,
        max_retries=1,
        use_responses_api=False,
    )


def _answer_text(content: str | list) -> str:
    if isinstance(content, str):
        return content.strip()
    return "".join(
        part if isinstance(part, str) else part.get("text", "")
        for part in content
        if isinstance(part, str) or isinstance(part, dict) and part.get("type") in ("text", "output_text")
    ).strip()


def invoke_with_fallback(
    messages: list[BaseMessage],
    provider: str | None = None,
    model: str | None = None,
    temperature: float = 0.2,
    callbacks: list[Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> LLMCallResult:
    settings = get_settings()
    chosen = (provider or settings.effective_provider).strip().lower()
    validate_provider_selection(chosen, model)
    if chosen == "local":
        raise ValueError("Local search does not call a language model.")
    primary = model or settings.llm_model.strip()
    candidates = [primary] + [m for m in settings.configured_models[1:] if m != primary]
    config = {"callbacks": callbacks or [], "metadata": metadata or {}}
    for candidate in candidates:
        try:
            response = build_chat_model(candidate, temperature).invoke(messages, config=config)
            text = _answer_text(response.content)
            if not text:
                raise ValueError("Empty response")
            usage = getattr(response, "usage_metadata", None) or {}
            # Preserve the existing numeric ledger field. No provider pricing is assumed.
            return LLMCallResult(
                text,
                chosen,
                candidate,
                int(usage.get("input_tokens", 0)),
                int(usage.get("output_tokens", 0)),
                0.0,
            )
        except Exception as exc:
            logger.warning("Configured model request failed (%s)", type(exc).__name__)
    raise RuntimeError("The configured language model did not return an answer.") from None
