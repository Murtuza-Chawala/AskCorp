# AskCorp Grok architecture walkthrough

Open `index.html` directly in a modern browser, or serve the directory with a static HTTP server. No build, account, credentials, backend or network requests are required. Every prompt, source, decision trace, response and token count is a **fictional illustration**, not live inference, benchmark output, implementation test evidence, current pricing advice or production compliance certification.

The walkthrough is intended to help a reviewer understand the architecture before exploring the actual source and runnable offline integration tests in [Grok quickstart](../grok-quickstart.md).

## Controls
- Policy lookup: scripted grounded answer and sample source citation.
- Expense approval: scripted pause, approve or reject; no real actions.
- Blocked request: illustrates refusal before an external API request.
- Reset: clear simulated state.

## Reproducible local script check

Run `node verify.cjs`. This deterministic DOM-fixture test exercises the actual inline JavaScript, all decision paths, sample cost arithmetic, and network isolation checks. It does not validate browser rendering or actual AskCorp integration; the latter is covered by the project's separate tests linked above.
