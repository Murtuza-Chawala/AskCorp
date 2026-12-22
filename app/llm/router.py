"""Multi-provider Free LLM Router with automatic fallback & token accounting.

Supports:
  1. Google Gemini API via OpenAI-compatible endpoint
     (`https://generativelanguage.googleapis.com/v1beta/openai/`)
     with automatic fallback across free/flash models on 503/429/timeouts.
  2. OpenRouter Free Models (`https://openrouter.ai/api/v1`) when OPENROUTER_API_KEY is set.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI

from app.config import get_settings

logger = logging.getLogger(__name__)

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

AVAILABLE_MODELS: list[dict[str, Any]] = [
    {
        "provider": "gemini",
        "model": "gemini-flash-lite-latest",
        "label": "Gemini Flash Lite (Recommended · Ultra-Fast Free)",
        "tier": "free",
    },
    {
        "provider": "gemini",
        "model": "gemini-3.5-flash",
        "label": "Gemini 3.5 Flash (Free)",
        "tier": "free",
    },
    {
        "provider": "gemini",
        "model": "gemini-3-flash-preview",
        "label": "Gemini 3 Flash Preview (Free)",
        "tier": "free",
    },
    {
        "provider": "openrouter",
        "model": "meta-llama/llama-3.3-70b-instruct:free",
        "label": "OpenRouter · Llama 3.3 70B (Free)",
        "tier": "free",
    },
    {
        "provider": "openrouter",
        "model": "qwen/qwen-2.5-72b-instruct:free",
        "label": "OpenRouter · Qwen 2.5 72B (Free)",
        "tier": "free",
    },
    {
        "provider": "openrouter",
        "model": "deepseek/deepseek-r1-0528:free",
        "label": "OpenRouter · DeepSeek R1 (Free)",
        "tier": "free",
    },
]


@dataclass
class LLMCallResult:
    content: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float


def build_chat_model(
    provider: str | None = None,
    model: str | None = None,
    temperature: float = 0.2,
    timeout: int = 30,
) -> tuple[ChatOpenAI, str, str]:
    settings = get_settings()
    chosen_provider = (provider or settings.default_llm_provider).lower().strip()

    if chosen_provider == "openrouter" and settings.openrouter_api_key:
        chosen_model = model or settings.default_openrouter_model
        llm = ChatOpenAI(
            model=chosen_model,
            api_key=settings.openrouter_api_key,
            base_url=OPENROUTER_BASE_URL,
            temperature=temperature,
            timeout=timeout,
            max_retries=1,
            default_headers={
                "HTTP-Referer": "http://localhost:8000",
                "X-Title": "AskCorp Enterprise AI Concierge",
            },
        )
        return llm, "openrouter", chosen_model

    # Default: Google Gemini (OpenAI-compatible endpoint)
    chosen_model = model or settings.default_gemini_model
    llm = ChatOpenAI(
        model=chosen_model,
        api_key=settings.gemini_api_key or "missing-key",
        base_url=GEMINI_OPENAI_BASE_URL,
        temperature=temperature,
        timeout=timeout,
        max_retries=1,
    )
    return llm, "gemini", chosen_model


def invoke_with_fallback(
    messages: list[BaseMessage],
    provider: str | None = None,
    model: str | None = None,
    temperature: float = 0.2,
    callbacks: list[Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> LLMCallResult:
    """Invoke LLM with automatic model fallback on transient 503/429/timeout failures."""
    settings = get_settings()
    chosen_provider = (provider or settings.default_llm_provider).lower().strip()

    candidates: list[tuple[str, str]] = []
    if chosen_provider == "openrouter" and settings.openrouter_api_key:
        candidates.append(("openrouter", model or settings.default_openrouter_model))
        if settings.gemini_api_key:
            candidates.append(("gemini", settings.default_gemini_model))
    else:
        primary = model or settings.default_gemini_model
        candidates.append(("gemini", primary))
        for fb in settings.gemini_fallbacks:
            if fb != primary:
                candidates.append(("gemini", fb))

    last_err: Exception | None = None
    invoke_config: dict[str, Any] = {}
    if callbacks:
        invoke_config["callbacks"] = callbacks
    if metadata:
        invoke_config["metadata"] = metadata

    for cand_provider, cand_model in candidates:
        try:
            llm, actual_prov, actual_model = build_chat_model(
                provider=cand_provider,
                model=cand_model,
                temperature=temperature,
            )
            resp = llm.invoke(messages, config=invoke_config or None)
            content = resp.content if isinstance(resp.content, str) else str(resp.content)
            usage = getattr(resp, "usage_metadata", None) or {}
            prompt_tok = int(usage.get("input_tokens") or usage.get("prompt_tokens") or max(1, sum(len(str(m.content)) for m in messages) // 4))
            comp_tok = int(usage.get("output_tokens") or usage.get("completion_tokens") or max(1, len(content) // 4))
            # Free tier actual cost = $0.00; keep clean zero for free tier
            return LLMCallResult(
                content=content.strip(),
                provider=actual_prov,
                model=actual_model,
                prompt_tokens=prompt_tok,
                completion_tokens=comp_tok,
                estimated_cost_usd=0.0,
            )
        except Exception as exc:
            logger.warning("LLM candidate %s/%s failed (%s); trying next fallback.", cand_provider, cand_model, exc)
            last_err = exc

    raise RuntimeError(f"All LLM candidates failed. Last error: {last_err}")


def list_provider_status() -> dict[str, Any]:
    settings = get_settings()
    return {
        "default_provider": settings.default_llm_provider,
        "default_model": settings.default_gemini_model if settings.default_llm_provider == "gemini" else settings.default_openrouter_model,
        "gemini_configured": bool(settings.gemini_api_key),
        "openrouter_configured": bool(settings.openrouter_api_key),
        "models": AVAILABLE_MODELS,
    }
