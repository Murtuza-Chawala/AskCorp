"""Multi-provider LLM Router with automatic fallback & token accounting.

Supports:
  1. Google Gemini API via OpenAI-compatible endpoint
     (`https://generativelanguage.googleapis.com/v1beta/openai/`)
     with automatic fallback across free/flash models on 503/429/timeouts.
  2. OpenRouter Free Models (`https://openrouter.ai/api/v1`) when OPENROUTER_API_KEY is set.
  3. Explicitly enabled Grok Responses API; never a paid fallback.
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
GROK_BASE_URL = "https://api.grok.com/v1"
GROK_MODELS = {"grok-4.7", "grok-4.7-latest"}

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


def validate_provider_selection(provider: str | None = None, model: str | None = None) -> None:
    """Reject unavailable paid configurations before graph/tool execution."""
    settings = get_settings()
    chosen = (provider or settings.effective_provider).strip().lower()
    if chosen == "local":
        if model and model != "extractive":
            raise ValueError("Local mode supports only extractive answers.")
        return
    if chosen == "gemini" and not settings.gemini_api_key.strip():
        raise ValueError("Gemini is not configured. Choose local mode.")
    if chosen == "openrouter" and not settings.openrouter_api_key.strip():
        raise ValueError("OpenRouter is not configured. Choose local mode.")
    if chosen == "grok":
        if not settings.grok_enabled or not settings.xai_api_key.strip():
            raise ValueError("Grok requires GROK_ENABLED=true and XAI_API_KEY; API requests may incur costs.")
        if (model or settings.default_grok_model) not in GROK_MODELS:
            raise ValueError("Unsupported Grok model for this cost-estimated integration.")
    elif chosen not in {"gemini", "openrouter"}:
        raise ValueError("Unsupported LLM provider.")


def build_chat_model(
    provider: str | None = None,
    model: str | None = None,
    temperature: float = 0.2,
    timeout: int = 30,
) -> tuple[ChatOpenAI, str, str]:
    settings = get_settings()
    chosen_provider = (provider or settings.effective_provider).lower().strip()
    if chosen_provider == "local":
        raise ValueError("Local mode does not use a language model.")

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

    if chosen_provider == "grok":
        validate_provider_selection(chosen_provider, model)
        chosen_model = model or settings.default_grok_model
        return ChatOpenAI(
            model=chosen_model, api_key=settings.xai_api_key, base_url=GROK_BASE_URL,
            use_responses_api=True, output_version="responses/v1", temperature=temperature,
            store=False, max_tokens=4096, timeout=max(timeout, 180), max_retries=0,
            reasoning={"effort": "low"},
        ), "grok", chosen_model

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
    chosen_provider = (provider or settings.effective_provider).lower().strip()
    if chosen_provider == "local":
        raise ValueError("Local mode does not use a language model.")

    candidates: list[tuple[str, str]] = []
    if chosen_provider == "grok":
        validate_provider_selection(chosen_provider, model)
        # No cross-provider routing of Grok-bound content and no paid fallback.
        candidates.append(("grok", model or settings.default_grok_model))
    elif chosen_provider == "openrouter" and settings.openrouter_api_key:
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
            if isinstance(resp.content, str):
                content = resp.content
            elif actual_prov == "grok":
                content = "".join(block.get("text", "") for block in resp.content
                                  if isinstance(block, dict) and block.get("type") in {"text", "output_text"})
            else:
                content = str(resp.content)
            if actual_prov == "grok" and not content.strip():
                raise RuntimeError("Grok returned no answer text.")
            usage = getattr(resp, "usage_metadata", None) or {}
            prompt_tok = int(usage.get("input_tokens") or usage.get("prompt_tokens") or max(1, sum(len(str(m.content)) for m in messages) // 4))
            comp_tok = int(usage.get("output_tokens") or usage.get("completion_tokens") or max(1, len(content) // 4))
            # Grok 4.7 standard-context listed rates (2026-12-24), no cache discounts.
            # Estimation excludes billing nuances, retries, long context and subscriptions.
            cost = (prompt_tok * 2.0 + comp_tok * 6.0) / 1_000_000 if actual_prov == "grok" else 0.0
            return LLMCallResult(
                content=content.strip(),
                provider=actual_prov,
                model=actual_model,
                prompt_tokens=prompt_tok,
                completion_tokens=comp_tok,
                estimated_cost_usd=cost,
            )
        except Exception as exc:
            if cand_provider == "grok":
                logger.warning("Grok request failed (%s).", type(exc).__name__)
                raise RuntimeError("Grok request failed; no cross-provider fallback was attempted.") from None
            logger.warning("LLM candidate %s/%s failed (%s); trying next fallback.", cand_provider, cand_model, exc)
            last_err = exc

    raise RuntimeError(f"All LLM candidates failed. Last error: {last_err}")


def list_provider_status() -> dict[str, Any]:
    settings = get_settings()
    return {
        "default_provider": settings.effective_provider,
        "default_model": settings.default_model_for(settings.effective_provider),
        "gemini_configured": bool(settings.gemini_api_key),
        "openrouter_configured": bool(settings.openrouter_api_key),
        "grok_configured": bool(settings.grok_enabled and settings.xai_api_key.strip()
                                and settings.default_grok_model in GROK_MODELS),
        "models": [{"provider": "local", "model": "extractive",
                    "label": "Local · Policy search + tools", "tier": "local"}, *AVAILABLE_MODELS, {"provider": "grok", "model": settings.default_grok_model,
                  "label": "Grok 4.7 (Paid · Opt-in)", "tier": "paid"}],
    }
