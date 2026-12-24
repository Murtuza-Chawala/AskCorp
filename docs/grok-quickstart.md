# Grok 4.7 backend (optional)

AskCorp is a synthetic-data portfolio demo, not a production deployment. Its
default Gemini and OpenRouter free-tier development paths remain unchanged and
require the corresponding provider credentials for live inference. Grok is
disabled unless deliberately configured. A configured Grok API is potentially
billable; the cost dashboard is a token-price estimate, not a spending cap.

## Reproduce offline (no credentials or Grok account needed)

From the repo root, install the project's declared requirements in your Python
environment, then run:

```bash
python -m pytest -q tests/test_grok_router.py tests/test_grok_api.py
```

The contract tests use synthetic API responses through HTTPX MockTransport,
including the actual request serializer and Responses API response parser.
The API smoke tests exercise FastAPI authentication, model selection, SSE/REST,
LangGraph agent routing, RAG, local SQLite and the approval interruption.
The offline RAG backend deliberately uses deterministic hashed vectors; it
does not download embedding models. Neither test suite calls or evaluates
the live Grok model.

## Optional live trial

1. Copy `.env.example` to `.env` and use synthetic demo data only.
2. Create your own Grok API key in the official provider console. Set
   `XAI_API_KEY` locally and `GROK_ENABLED=true`. Never commit a key.
3. Start AskCorp (see the main README). Select Grok 4.7 in the chat UI; or
   additionally use `DEFAULT_LLM_PROVIDER=grok` to make it the default.
4. Ask a demo HR policy question, then a synthetic expense approval question.
   Inspect the cited policy chunks, token trace and estimate before approving
   any demonstration write. Review actual usage in the provider console.

The adapter sends requests to `https://api.grok.com/v1/responses` with
`store=false`, low reasoning effort and a 4096-output-token cap. Grok is never
a fallback from Gemini or OpenRouter. Its failures do not resend the prompt
to another provider. Do not interpret request storage settings as a guarantee
of provider-wide data retention.

The token rates used for the UI estimate are the documented standard-context
Grok 4.7 rates as of 2026-12-24, ignoring caching discounts; actual billing may
differ, especially for long context, failed calls or subscription benefits.
The finance approval resume is deterministic and requires no second LLM call.

## Next evaluation

With explicit permission and a small provider-side budget, compare Grok and
the existing baseline on the same 15 synthetic golden cases. Record routing,
citations, HITL correctness, PII behavior, latency, token counts and provider
usage. The existing evaluation screenshots are not Grok results, and no live
quality or performance claims are made by the mocked tests.

Official reference:
- [Grok 4.7 developer guide](https://docs.grok.com/developers/grok-4-7)
- [Model and token rates](https://docs.grok.com/developers/models/grok-4.7)
