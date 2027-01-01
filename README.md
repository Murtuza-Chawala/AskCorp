<div align="center">

# AskCorp

**Ask about leave, check a VPN incident or submit a claim. Follow the agents, inspect policy evidence and review the database write before it happens.**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph%20%2B%20HITL-1C3C3C?style=for-the-badge)](https://langchain-ai.github.io/langgraph/)
[![FastMCP](https://img.shields.io/badge/FastMCP-SQLite%20Tools-6366F1?style=for-the-badge)](https://github.com/jlowin/fastmcp)
[![Docker](https://img.shields.io/badge/Docker-Multi--Stage%20Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://www.docker.com/)
[![API Cost](https://img.shields.io/badge/API%20Cost-Free%20tier%20%7C%20optional%20paid-10B981?style=for-the-badge)](#optional-free-cloud-integrations)
[![License: MIT](https://img.shields.io/badge/License-MIT-F59E0B?style=for-the-badge)](LICENSE)

</div>

---

## Run the real workspace without API keys

AskCorp is a portfolio project with fictional employees and policies. Local mode uses keyword routing, policy excerpts, FAISS, BM25 and SQLite tools inside the same LangGraph workflow as cloud mode. No model weights or hosted inference are needed after installing the Python dependencies.

```sh
git clone https://github.com/Murtuza-Chawala/AskCorp.git
cd AskCorp
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell users can run .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --port 8000
```

Open [the workspace](http://localhost:8000) and sign in as **Murtuza**. Choose **Multi-agent** to see a leave balance and VPN health together. Open the retrieved sections to inspect their wording and search ranks.

![Local HR and IT answer with real tool results and an execution trace](docs/screenshots/local-workspace.jpg)

### Take a claim from preview to decision

| Try this | Look for |
| --- | --- |
| Open **Preview expense** and select Client Meals | ₹4,500 requires a manager. Change it to ₹12,500 and the reviewer changes to admin. |
| Choose **Request approval** | The workflow pauses. The ledger stays unchanged. |
| Open **Approvals** and switch to Priya or Arjun | An eligible second person can add a note and approve or reject. |
| Switch back to Murtuza | Review the decision, then check the expense in the workspace after approval. |
| As a manager, open **Observability** and run the 15 local checks | The evaluation uses disposable tickets, claims and traces. Only its report stays in the workspace. |

<details>
<summary>See the mobile expense preview</summary>

<img src="docs/screenshots/expense-preview.jpg" width="320" alt="Expense limit and admin review on a mobile screen" />

</details>

**Scope.** Keep this demo on localhost. Persona switching is intentionally open, receipts are simulated and the stand-alone MCP server assumes a trusted caller. Use synthetic inputs. Local mode quotes matching passages and has no conversational memory. It cannot reliably interpret every phrasing or enforce every policy condition. Cloud models are optional and can incur charges.

[Docker setup](#-run-with-docker-compose-recommended) · [Tests](#-running-tests--15-case-golden-evals) · [Grok integration](docs/grok-quickstart.md) · [Scripted walkthrough](docs/grok-showcase/index.html)

---

## 📋 Table of Contents

- [What is AskCorp?](#-what-is-askcorp)
- [Architecture Flow](#-architecture-flow)
- [Screenshots Showcase](#-screenshots-showcase)
- [Tech Stack](#️-tech-stack)
- [Project Structure](#-project-structure)
- [Run with Docker Compose (Recommended)](#-run-with-docker-compose-recommended)
- [Quickstart (Local Python)](#-quickstart-local-python)
- [Interactive SSO, RBAC & HITL Walkthrough](#-interactive-sso-rbac--hitl-walkthrough)
- [FastMCP Enterprise Tool Catalog](#-fastmcp-enterprise-tool-catalog)
- [REST & SSE API Reference](#-rest--sse-api-reference)
- [Running Tests & 15-Case Golden Evals](#-running-tests--15-case-golden-evals)
- [Optional Free Cloud Integrations](#-optional-free-cloud-integrations)
- [License](#-license)

---

## 💡 What is AskCorp?

> **Portfolio demo:** The included policy documents, users, approvals and transactions are synthetic demonstration data. This project is not a production deployment and does not claim guaranteed accuracy or security. Optional cloud providers may have costs or quotas. The evaluation screenshot records one demo run (13/15 passing); it is not a general benchmark.

In most enterprises, employee workflows are fragmented across HR portals, IT Service Desk ticketing tools, Finance reimbursement sheets, and dozens of scattered policy PDFs.

**AskCorp** unifies **HR**, **IT Service Desk**, and **Finance** behind a single conversational enterprise concierge featuring:

- 🛡️ **Input checks** — Pattern matching flags common injection attempts and masks recognized personal identifiers in incoming chat text before checkpointing.
- 🧭 **Multi-Agent LangGraph Orchestration** — A Supervisor router plans single- or multi-agent execution (e.g., `["hr", "it"]`) over a durable `SqliteSaver`-backed `StateGraph`.
- 📚 **Citation-backed Hybrid RAG** — Combines dense semantic vectors (**FAISS + FastEmbed ONNX `BAAI/bge-small-en-v1.5`**) with exact lexical matching (**BM25Okapi**), department metadata filters, and **Reciprocal Rank Fusion (RRF)** with inline `[doc#section]` citations.
- ⏸️ **Restart-Safe Native HITL Approvals** — High-risk database writes (Finance expenses, HR leave commits) suspend cleanly via LangGraph's native `interrupt()` and resume via `Command(resume=...)` only after a **Manager** or **Admin** approves through RBAC-enforced JWT auth.
- 🔧 **Standardized FastMCP Tools** — 9 least-privilege Read/Write MCP tools backed by SQLite, runnable both in-process and as a standalone MCP server.
- 📊 **Built-in Observability & Automated Evals** — Live node-by-node span waterfalls, RBAC audit trail, optional **Langfuse Cloud** streaming, and a **15-case Golden Dataset + LLM-as-a-Judge** scorecard.
- 💰 **Free-tier development setup** — Supports Google Gemini free-tier models (with 503/429 fallback) and optional OpenRouter free models, subject to provider availability and limits.

---

## 🧭 Architecture Flow

```mermaid
flowchart TD
    U[Employee via Google OIDC / Enterprise SSO JWT] --> G[1. Safety Guardrail Node<br/>Prompt Injection Block + PII Redaction]
    G -- Blocked --> X[Safe Refusal + Audit Log]
    G -- Clean / Redacted --> S[2. LangGraph Supervisor<br/>Multi-Agent Intent Planner]
    S --> HR[HR Specialist Agent<br/>Hybrid RAG + FastMCP Leaves]
    S --> IT[IT Service Desk Agent<br/>Hybrid RAG + FastMCP Status / Tickets]
    S --> FIN[Finance Specialist Agent<br/>Hybrid RAG + Policy Dry-Run]
    HR & FIN -- Write Action --> HITL[4. Native LangGraph interrupt()<br/>SqliteSaver Checkpoint Pause]
    HITL -- Manager / Admin Command(resume) --> MCP[(FastMCP SQLite Tools)]
    HR & IT & FIN & HITL --> SYN[5. Grounded Synthesizer<br/>Inline Citations + Trace Waterfall]
    SYN --> OBS[Langfuse Callback + Local SQLite Telemetry]
```

---

## 📸 Screenshots Showcase


> Older screenshots below show the previous app design unless explicitly labelled as the redesigned build.
### 1. Enterprise SSO & RBAC Persona Sign-In
Real **Google OAuth 2.0 / OIDC** support paired with an instant **Enterprise SSO IdP Simulator** issuing HS256 JWT tokens across `EMPLOYEE`, `MANAGER`, and `ADMIN` personas.

![AskCorp Enterprise SSO Login](docs/screenshots/01-sso-login.png)

### 2. Concierge Chat, Inline Citations & Live LangGraph `interrupt()` HITL Pause
Ask a Finance reimbursement question and watch the right-hand **Live LangGraph Execution** visualizer trace every node (`Guardrail → Supervisor → Finance Agent → HITL interrupt() PAUSED`) alongside live SQLite/MCP state and verifiable policy citations.

![AskCorp Concierge Chat and Live LangGraph HITL Pause](docs/screenshots/02-concierge-chat-hitl.png)

### 3. Manager HITL Approval Inbox (RBAC-Protected Resume)
Switch to a `MANAGER` or `ADMIN` persona to inspect frozen `SqliteSaver` checkpoints and click **Approve & Resume Graph** — triggering `Command(resume=...)` and committing the transaction through FastMCP.

![AskCorp HITL Approval Inbox](docs/screenshots/03-hitl-approvals.png)

### 4. Observability, Trace Waterfall & 15-Case LLM-as-a-Judge Eval Scorecard
Track total runs, end-to-end latency, token usage, blocked prompt injections, PII redactions, HITL pauses, estimated API costs, and run the automated 15-case Golden Evaluation Suite directly from the UI.

![AskCorp Observability and LLM-as-a-Judge Evals](docs/screenshots/04-observability-evals.png)

### 5. Hybrid RAG Studio (FAISS + BM25 + RRF Inspector & Hot-Ingestion)
Test queries live to inspect **RRF score**, **FAISS semantic rank**, and **BM25 lexical rank** per policy chunk, filter by department, and hot-ingest new Markdown policies with zero downtime.

![AskCorp Hybrid RAG Studio](docs/screenshots/05-hybrid-rag-studio.png)

### 6. Built-in Architecture Walkthrough & FastMCP Tool Catalog
Interactive architecture reference and live catalog of all 9 least-privilege FastMCP Read/Write tools.

![AskCorp Architecture and FastMCP Tools Catalog](docs/screenshots/06-architecture-mcp.png)

---

## 🛠️ Tech Stack

| Layer | Technology | Why It Matters |
| :--- | :--- | :--- |
| **Multi-Agent Orchestration** | **LangGraph** (`StateGraph`, `SqliteSaver`, `interrupt()`, `Command`) | Durable stateful graph, multi-agent routing, restart-safe native HITL checkpoints |
| **Enterprise Tools** | **FastMCP** over SQLite | Standardized least-privilege Read/Write MCP tools across HR, IT, and Finance |
| **Hybrid RAG** | **FAISS** (`FastEmbed` ONNX) + **BM25Okapi** + **RRF** | Combines semantic search with exact keyword matching, metadata filters & inline citations |
| **Safety Guardrails** | Prompt Injection Detector + Regex PII Redactor | Blocks jailbreaks/SQL/HITL bypasses & redacts emails/cards/SSN/PAN/Aadhaar before LLM |
| **LLM Router** | **Google Gemini** (OpenAI-compat) + **OpenRouter Free** + **Grok 4.7** (opt-in) | Multi-model fallback on 503/429 + live model switcher; optional paid Grok (never a fallback) |
| **Auth & Security** | **Google OAuth2 / OIDC** + **Enterprise SSO IdP** + **JWT & RBAC** | Employee / Manager / Admin persona roles gating HITL approvals & Admin actions |
| **Observability** | **Langfuse** `CallbackHandler` + Local SQLite Trace Explorer | Live node-by-node span waterfall, latency, tokens, guardrail metrics & audit logs |
| **Evaluations** | **Pytest** + **15-Case Golden Dataset** + **LLM-as-a-Judge** | Automated quality gates for routing accuracy, groundedness (1–5), HITL & security |
| **Backend & UI** | **FastAPI** (REST + SSE) + Dark Enterprise SPA | Real-time LangGraph visualizer, inline HITL cards, Hybrid RAG Studio, Eval Scorecard |
| **Containerization** | **Multi-stage Dockerfile** + **Docker Compose** | Non-root slim Python 3.12 container with `HEALTHCHECK` and persistent SQLite volumes |

---

## 📁 Project Structure

```text
AskCorp/
├── app/
│   ├── auth/
│   │   └── sso.py                 # Google OAuth 2.0 / OIDC + Enterprise SSO IdP + JWT + RBAC
│   ├── graph/
│   │   ├── guardrails.py          # Pre-LLM prompt injection defense + PII redactor
│   │   └── workflow.py            # LangGraph StateGraph, Supervisor, Specialists & HITL interrupt()
│   ├── llm/
│   │   └── router.py              # Free-tier Gemini/OpenRouter and optional opt-in Grok Responses
│   ├── observability/
│   │   └── telemetry.py           # Langfuse CallbackHandler + SQLite span waterfall store
│   ├── rag/
│   │   └── engine.py              # Section-aware Markdown chunker + FAISS + BM25 + RRF engine
│   ├── config.py                  # Pydantic Settings (.env backed)
│   ├── database.py                # SQLite schema, WAL mode, realistic enterprise seed data
│   └── main.py                    # FastAPI app (REST + SSE streaming + Static SPA)
├── mcp_server/
│   └── server.py                  # FastMCP server exposing 9 least-privilege HR/IT/Finance tools
├── data/
│   └── docs/                      # Enterprise Markdown policies with YAML metadata
│       ├── expense_policy.md
│       ├── it_security.md
│       ├── leave_policy.md
│       ├── onboarding_benefits.md
│       └── remote_work.md
├── evals/
│   ├── golden_dataset.json        # 15-case Golden Evaluation Dataset
│   └── run_evals.py               # Automated runner + LLM-as-a-Judge groundedness scorer
├── frontend/
│   ├── index.html                 # 5-tab Dark Enterprise SPA
│   ├── app.js                     # SSE stream client, live graph animator, RAG & Admin UI
│   └── styles.css                 # Modern dark-mode design system
├── tests/
│   ├── test_api_auth.py           # Health, SSO & RBAC 403 enforcement tests
│   ├── test_golden_evals.py       # Pytest CI eval gate
│   ├── test_graph_hitl.py         # LangGraph guardrail + interrupt()/Command(resume) tests
│   ├── test_guardrails.py         # Prompt injection, SQL/HITL bypass & PII redaction tests
│   ├── test_mcp_tools.py          # FastMCP HR/IT/Finance tool tests
│   └── test_rag.py                # Hybrid RAG indexing & department metadata filter tests
├── docs/screenshots/              # Live UI screenshots showcased above
├── Dockerfile                     # Multi-stage non-root Python 3.12 production image
├── docker-compose.yml             # Main AskCorp service + optional standalone FastMCP profile
├── .dockerignore
├── .env.example                   # Environment template (copy to .env)
├── pytest.ini
├── requirements.txt
└── LICENSE                        # MIT License
```

---

## 🐳 Run with Docker Compose (Recommended)

AskCorp ships with a **multi-stage `Dockerfile`** (Python 3.12 slim, non-root `askcorp` user, built-in `HEALTHCHECK`) and **`docker-compose.yml`** with persistent named SQLite volumes.

### 1. Configure environment variables

```bash
git clone https://github.com/Murtuza-Chawala/AskCorp.git
cd AskCorp

cp .env.example .env
# Leave the keys blank for local mode.
# (Optional: add OPENROUTER_API_KEY, LANGFUSE_*, or GOOGLE_CLIENT_* keys)
```

### 2. Build & start AskCorp

```bash
docker compose up --build
```

Once healthy:
- **Web UI & API**: `http://localhost:8000`
- **OpenAPI / Swagger Docs**: `http://localhost:8000/docs`
- **Healthcheck**: `http://localhost:8000/api/health`

### 3. Optional: Run the standalone FastMCP server container

To expose the FastMCP server alongside the main concierge container (for external MCP clients):

```bash
docker compose --profile mcp up --build
```

### 4. Standalone `docker build` / `docker run` (without Compose)

```bash
docker build -t askcorp:latest .
docker run -d \
  --name askcorp-concierge \
  -p 127.0.0.1:8000:8000 \
  --env-file .env \
  -v askcorp_data:/app/data \
  askcorp:latest
```

### 5. Useful Docker commands

```bash
# View live container logs
docker compose logs -f askcorp

# Check container health status
docker inspect --format='{{.State.Health.Status}}' askcorp-concierge

# Stop containers (preserves SQLite volume)
docker compose down

# Stop and reset SQLite data cleanly
docker compose down -v
```

---

## 🚀 Quickstart (Local Python)

Use Python 3.12 for the following commands.

```bash
# 1. Clone & enter repository
git clone https://github.com/Murtuza-Chawala/AskCorp.git
cd AskCorp

# 2. Configure optional integrations (blank keys use local mode)
cp .env.example .env

# 3. Create virtual environment & install dependencies
python -m venv .venv

# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt

# 4. Launch AskCorp (FastAPI + Interactive Web UI)
uvicorn app.main:app --reload --port 8000
```

Open **http://localhost:8000** in your browser!

With no provider key, the default Gemini configuration resolves to local mode. Set `DEFAULT_LLM_PROVIDER=local` to force local startup even with credentials present. Local startup uses feature hashing for vector search. A configured cloud startup can download the FastEmbed ONNX model. The index is shared across chat modes. Switching modes in the UI selects the response engine for that request.

---

## 🔐 Interactive SSO, RBAC & HITL Walkthrough

See [the expense walkthrough](#take-a-claim-from-preview-to-decision). For leave, try `Submit 2 days of casual leave starting YYYY-MM-DD` with a future date. Incomplete requests ask for details. Each submission needs its own message.

- Requests above the standard category limit or above ₹10,000 require an admin in this demo. Reviewers cannot decide their own requests.
- Each chat message starts a new durable run. Omit `thread_id` or pass a unique ID. Reusing an ID returns a conflict over REST or an error event over SSE. Save the returned ID for the decision endpoint. Clearing chat only clears the visible transcript.
- The decision, ledger write and audit entry share a SQLite transaction. The LangGraph checkpoint database is separate. Run one server process for this prototype.
- The demo role selector is separate from optional Google sign-in. Do not expose it to untrusted users.

---

## 🔧 FastMCP Enterprise Tool Catalog

Defined in `mcp_server/server.py` (runnable in-process or standalone via `python -m mcp_server.server`):

| Tool Name | Domain | Access Boundary | Description |
| :--- | :---: | :---: | :--- |
| `get_leave_balance` | HR | `READ` | Fetch employee Privilege, Sick, Paternity & Casual leave balances |
| `list_leave_requests` | HR | `READ` | List recent leave requests submitted by an employee |
| `submit_leave_request` | HR | `WRITE (HITL)` | Commit an approved leave request to HR DB & deduct balance |
| `get_it_service_status` | IT | `READ` | Check live health & latency of VPN, SSO, M365, Jira & GitLab |
| `list_it_tickets` | IT | `READ` | List existing IT Service Desk incident tickets |
| `create_it_ticket` | IT | `WRITE` | Raise a `P1`–`P4` IT support incident ticket in SQLite |
| `list_expenses` | Finance | `READ` | List recorded employee expense claims in the Finance ledger |
| `validate_expense_policy` | Finance | `READ (Dry-Run)` | Validate claim amount against category policy limits before HITL |
| `record_approved_expense` | Finance | `WRITE (HITL)` | Commit a manager-approved expense claim to SQLite ledger |

---

## 🌐 REST & SSE API Reference

| Method | Endpoint | Auth / Role | Purpose |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/health` | Public | Healthcheck, RAG chunk count, embedding & integration status |
| `GET` | `/api/auth/config` | Public | SSO configuration & demo personas |
| `POST` | `/api/auth/sso/demo-login` | Public | Issue HS256 JWT cookie & bearer token for SSO persona |
| `GET` | `/api/auth/google/login` | Public | Initiate Google OAuth 2.0 / OIDC login flow |
| `POST` | `/api/chat` | Authenticated | Run synchronous LangGraph multi-agent turn |
| `POST` | `/api/chat/stream` | Authenticated | Stream real-time SSE node spans + final cited answer |
| `GET` | `/api/expenses/preview` | Authenticated | Read-only policy check with `category` and `amount` in INR |
| `GET` | `/api/hitl/pending` | Authenticated | Employees see their own requests. Reviewers see the shared inbox. |
| `POST` | `/api/hitl/decide` | `manager` / `admin` | Resume paused LangGraph thread via `Command(resume=...)` |
| `GET` | `/api/workspace/snapshot` | Authenticated | Personal balances, tickets and expenses plus shared IT health |
| `GET` | `/api/kb/search` | Authenticated | Interactive Hybrid RAG search returning FAISS, BM25 & RRF ranks |
| `POST` | `/api/kb/upload` | `manager` / `admin` | Hot-ingest a new Markdown policy and rebuild FAISS + BM25 index |
| `GET` | `/api/admin/observability` | `manager` / `admin` | KPI metrics, span trace waterfall & latest eval run |
| `GET` | `/api/admin/audit-logs` | `manager` / `admin` | RBAC & security audit trail |
| `POST` | `/api/evals/run` | `manager` / `admin` | Run local checks by default. Use `?mode=configured` for the configured provider and optional judge. |

---

## 🧪 Running Tests & 15-Case Golden Evals

```bash
# No API credentials needed
python -m pytest -q

# Optional desktop and mobile browser checks
python -m pip install playwright
python -m playwright install chromium
python scripts/check_workspace.py

# Run with the server's configured provider. Cloud usage may incur charges.
python -m evals.run_evals
```

The 15 local cases require the exact set of routed domains, guardrail outcome, expected approval state, every expected keyword and the expected document among retrieved sources. This checks repeatable behavior on the included fixtures. It does not measure general model quality. The local report leaves groundedness unrated. A missing or invalid required judge response fails the case.

Tests use temporary databases and mocked Grok responses. For live evaluation, configure the desired provider explicitly and use the CLI above. Only use synthetic data with external providers.

---

## 🔌 Optional Free Cloud Integrations

Zero code changes required — just populate the corresponding variables in `.env`:

- **Langfuse Cloud (Free Tier)**: Set `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` (from [cloud.langfuse.com](https://cloud.langfuse.com)) to send model-backed workflow traces to Langfuse Cloud alongside the built-in SQLite Trace Explorer.
- **Google OAuth 2.0 / OIDC**: Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` with authorized redirect URI `http://localhost:8000/api/auth/google/callback`.
- **Optional Grok 4.7 (paid):** Set `GROK_ENABLED=true` and supply your own `XAI_API_KEY` server-side; leave both unset for the original free-tier workflow. Select Grok 4.7 from the chat dropdown, or set `DEFAULT_LLM_PROVIDER=grok`. Requests use the [official Responses endpoint](https://docs.grok.com/developers/grok-4-7), with storage disabled, low reasoning effort and a 4096-token output cap. Grok is never a fallback from free providers, and Grok failures do not transmit prompts to a different provider. Use synthetic data only unless you have an appropriate data agreement; the storage option is not a guarantee of provider retention behavior. The dashboard estimates token charges using standard-context listed rates ($2/M input, $6/M output, without cache discounts; checked 2026-12-24). This is not an invoice or a spending cap. Check actual [provider pricing](https://docs.grok.com/developers/models/grok-4.7) and console usage. See the [Grok quickstart and offline smoke workflow](docs/grok-quickstart.md) for a reproducible, credential-free HTTP-contract and app-level test; live API quality and costs have not been verified.
- **OpenRouter Free Models**: Set `OPENROUTER_API_KEY` (from [openrouter.ai/keys](https://openrouter.ai/keys)) to live-switch between Gemini Flash, Llama 3.3 70B, Qwen 2.5 72B, and DeepSeek R1 free models directly from the chat UI dropdown.

---

## 📄 License

Distributed under the **MIT License**. See [`LICENSE`](LICENSE) for details.

---

<div align="center">
  Built with ⚡ by <a href="https://github.com/Murtuza-Chawala"><b>Murtuza Chawala</b></a>
</div>
