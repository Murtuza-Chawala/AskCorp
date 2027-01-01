# AskCorp

Ask about time off, check a VPN incident or submit an expense in one place. AskCorp routes the question to HR, IT or Finance and shows the records and policy sections behind the answer.

**Runs locally without API keys.** Connect a language model when you need one. The same tools, policy checks and approvals work in either mode.

![AskCorp home with a question box, recent activity, time off balances and VPN status](docs/screenshots/local-workspace.jpg)

[Quick start](#quick-start) · [Try an approval](#try-an-approval) · [Connect a model](#connect-a-model) · [How it works](#how-it-works) · [Tests](#tests)

## Quick start

Use Python 3.12. The first launch creates the SQLite databases and indexes the [sample policies](data/docs).

```sh
git clone https://github.com/Murtuza-Chawala/AskCorp.git
cd AskCorp
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --port 8000
```

On Windows PowerShell, activate the environment with `.venv\Scripts\Activate.ps1`. For Docker, copy [`.env.example`](.env.example) to `.env` and run `docker compose up --build` instead of the Python setup.

Open [localhost:8000](http://localhost:8000) and choose **Murtuza Chawala**. Select **More → Check leave and VPN together**. Expand **Sources** to read the retrieved sections or **Execution details** to inspect routing, timings and tool results.

![One question answered by the HR and IT agents, with expandable sources and execution details](docs/screenshots/answer.jpg)

## Try an approval

1. Open **Preview expense**, keep **Client Meals** selected and enter **₹12,500**. The preview shows the ₹5,000 limit and who can approve the claim. It leaves the ledger untouched.
2. Change the amount to **₹4,500** and select **Request approval**. Open **Approvals** to see the pending request.
3. Switch to **Priya Deshmukh** using the profile menu. Add a note and approve or reject the request. Switch back to Murtuza to see the decision.

Only a different reviewer can decide. Managers can handle standard claims. Claims above the category limit or ₹10,000 require an admin such as **Arjun Mehta**. Leave requests also wait for review. IT tickets open immediately.

<p align="center">
  <img src="docs/screenshots/mobile.jpg" width="36%" alt="AskCorp home on mobile with shortcuts and recent activity">
  &nbsp;&nbsp;
  <img src="docs/screenshots/expense-preview.jpg" width="36%" alt="Mobile expense preview showing a ₹12,500 claim that needs admin review">
</p>

## Connect a model

**Local search** uses keyword routing, policy excerpts and database tools. It needs no model downloads or inference service. The supervisor, specialist agents and optional evaluation judge share [one model adapter](app/llm/router.py) when you enable inference.

Copy [`.env.example`](.env.example) to `.env`, choose **one** connection method and restart the server.

### Chat Completions endpoint

Use the API root of a compatible local server or hosted gateway. Replace the example model ID with one served by your endpoint. The client appends `/chat/completions`.

```dotenv
DEFAULT_LLM_PROVIDER=local
LLM_BASE_URL=http://127.0.0.1:9000/v1
LLM_MODEL=your-model-id
LLM_API_KEY=
```

Supply `LLM_API_KEY` if the endpoint requires it. Inside Docker, use an address reachable from the app container.

### Python adapter

For a different protocol, leave `LLM_BASE_URL` blank and point `LLM_FACTORY` at a trusted, importable Python callable on the server.

```dotenv
LLM_FACTORY=my_adapter:build
LLM_MODEL=your-model-id
```

Implement `build(*, model, temperature, timeout)` in `my_adapter.py`. Return a LangChain chat model whose `invoke(messages, config=...)` produces a message with text content. The adapter owns its SDK and credentials. See the [adapter contract tests](tests/test_model_router.py).

### Selection and migration

- The composer lists local search and the models enabled by the server. Set `DEFAULT_LLM_PROVIDER=configured` to select the configured model by default. With that default, the search index may download FastEmbed weights on first use.
- Optional `LLM_FALLBACK_MODELS` is a comma-separated list of alternative model IDs on the same connection. Retries and fallbacks can incur charges. The legacy numeric cost field stays at zero because AskCorp has no pricing table.
- Replace earlier vendor-specific environment variables with the settings above. API clients should read `GET /api/models` and send `provider` as `local` or `configured`. The browser cannot supply a server URL or Python module.

## How it works

| Component | Responsibility |
| --- | --- |
| [FastAPI](app/main.py) | Serves the workspace, signs demo sessions, checks roles and streams graph events over SSE. |
| [LangGraph workflow](app/graph/workflow.py) | Checks input, routes to one or more specialists and pauses for a reviewer before committing leave or expenses. |
| [Policy retrieval](app/rag/engine.py) | Combines FAISS and BM25 rankings with reciprocal rank fusion. Local mode uses hashed features. |
| [FastMCP tools](mcp_server/server.py) | Nine functions read balances and service status, validate claims, create tickets and record approved requests. |
| [SQLite storage](app/database.py) | Stores demo records, request IDs, review decisions and audit history. Graph checkpoints use a separate database. |

Each question starts an independent run. If you supply a `thread_id`, use it once. The approval endpoint resumes the saved run, and the decision and business record share a transaction. A duplicate decision cannot create a second expense.

### API

Explore the [interactive API reference](http://localhost:8000/docs) while the server is running.

| Route | Purpose |
| --- | --- |
| `POST /api/auth/sso/demo-login` | Start a demo session with `{"email":"murtuza.chawala@askcorp.io"}`. |
| `GET /api/workspace/snapshot` | Read the current employee’s records and shared service status. |
| `GET /api/models` | List the available choices and default model. |
| `POST /api/chat` or `POST /api/chat/stream` | Send `{"message":"Check my leave balance","provider":"local"}` and receive JSON or server-sent events. |
| `GET /api/expenses/preview` | Check `category` and `amount` in INR without submitting a claim. |
| `GET /api/hitl/pending` and `POST /api/hitl/decide` | Read visible requests or submit a reviewer decision with `thread_id`, `decision` and an optional `comment`. |
| `GET /api/kb/search` and `POST /api/kb/upload` | Find policy sections or add a Markdown policy as a manager or admin. |
| `GET /api/admin/observability` and `GET /api/admin/audit-logs` | Inspect traces and audit records as a reviewer. |

### Demo boundaries

Use synthetic data and keep the demo on localhost. Anyone who can access the demo sign-in can switch roles. Optional Google sign-in leaves the profile simulator enabled. The standalone FastMCP server exposes tools directly and should only be run with trusted local clients.

A configured model can receive questions, policy excerpts and tool results. Optional Langfuse tracing can send additional execution data. Review the [integration settings](.env.example) before enabling either service. Keep secrets out of version control.

## Tests

```sh
python -m pytest -q
node --check frontend/app.js
node --check frontend/landscape.js

# Optional browser checks with disposable data
python -m pip install playwright
python -m playwright install chromium
python scripts/check_workspace.py
```

Set `CAPTURE=1` when running the browser script to refresh the four README screenshots from the app.

Managers and admins can run **Activity → Run 15 local checks** or `POST /api/evals/run`. The [evaluation suite](evals/run_evals.py) checks routing, privacy handling, expected content, citations and approval behavior using temporary records. Only the report is saved. Local checks skip model grading.

To include the configured model and judge, use `POST /api/evals/run?mode=configured`. The CLI command `python -m evals.run_evals` follows the server default. Model calls may incur charges.

## License

[MIT](LICENSE) · Murtuza Chawala. Bundled [DM Sans](frontend/fonts/dm-sans-LICENSE.txt) and [Newsreader](frontend/fonts/newsreader-LICENSE.txt) fonts are distributed under the SIL Open Font License.
