# Grok workspace UI verification

The redesigned UI was tested locally in Chromium 156 on 24 December 2026 against the actual FastAPI/LangGraph application using a synthetic SQLite database and an in-process mocked Grok Responses HTTP transport. This is not live inference, a performance benchmark, or production validation.

## Verified flows

- Demo persona sign-in and optional Grok model selection; the composer displays a potential API cost warning.
- Employee submits a fictional expense, sees the cited response and the paused approval gate.
- Manager switches persona, opens the approval inbox, approves the synthetic request and sees its approved status.
- Concierge, approvals, observability, knowledge base and architecture navigation.
- Starting a fresh conversation clears the old feed.
- At a 390px mobile viewport: no body horizontal overflow; execution inspector remains available.
- No uncaught browser page errors during these flows.
- Standalone offline architecture walkthrough: policy/citation display, approval, blocked request, zero example cost when blocked, and no horizontal overflow at 390px.

The five new screenshots in this directory show actual rendered UI using synthetic records; the Grok response in the expense screenshot is scripted by the test fixture. The original screenshots elsewhere in the README show the previous design.

For reproducible backend evidence use the tests and instructions in [Grok quickstart](grok-quickstart.md). For the standalone simulation use [the walkthrough](grok-showcase/index.html) and run `node docs/grok-showcase/verify.cjs`. Browser verification above was a local integration smoke test, not a published CI workflow.
