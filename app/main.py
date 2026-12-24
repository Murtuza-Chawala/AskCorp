"""AskCorp FastAPI Backend — REST + SSE Streaming + SSO/RBAC + HITL + Admin & Eval APIs."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.auth.sso import (
    COOKIE_NAME,
    authenticate_demo_sso,
    build_google_auth_url,
    exchange_google_code,
    get_current_user,
    get_sso_personas,
    require_roles,
)
from app.config import get_settings
from app.database import get_conn, init_db, log_audit
from app.graph.workflow import get_brain
from app.llm.router import list_provider_status, validate_provider_selection
from app.observability.telemetry import get_observability_summary
from app.rag.engine import get_rag_engine
from mcp_server.server import (
    _get_it_service_status,
    _get_leave_balance,
    _list_expenses,
    _list_it_tickets,
    _list_leave_requests,
    get_mcp_tool_catalog,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("askcorp.api")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    rag_stats = get_rag_engine().reindex()
    logger.info("AskCorp initialized | DB ready | RAG indexed: %s", rag_stats)
    yield


app = FastAPI(
    title="AskCorp — Enterprise Multi-Agent AI Concierge",
    version="1.0.0",
    description="LangGraph Multi-Agent Concierge with Hybrid RAG, FastMCP, Native HITL, SSO/RBAC, Langfuse Observability, and LLM-as-a-Judge Evals.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------

class DemoLoginRequest(BaseModel):
    email: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    thread_id: str | None = None
    provider: str | None = None
    model: str | None = None


class HITLDecisionRequest(BaseModel):
    thread_id: str
    decision: Literal["approve", "reject"]
    comment: str = ""


class KBUploadRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=80)
    title: str = Field(..., min_length=1, max_length=120)
    department: Literal["HR", "IT", "Finance", "General"] = "HR"
    content: str = Field(..., min_length=20)


# ---------------------------------------------------------------------------
# Health & Models
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health() -> dict[str, Any]:
    settings = get_settings()
    rag = get_rag_engine()
    return {
        "status": "healthy",
        "app": settings.app_name,
        "env": settings.app_env,
        "rag_chunks": len(rag.chunks),
        "embedding_backend": rag.embedder.backend_name,
        "langfuse_cloud_enabled": settings.langfuse_enabled,
        "google_sso_enabled": settings.google_sso_enabled,
    }


@app.get("/api/models")
def models(_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return list_provider_status()


# ---------------------------------------------------------------------------
# Auth: Enterprise SSO Simulator + Real Google OAuth 2.0 / OIDC + JWT
# ---------------------------------------------------------------------------

@app.get("/api/auth/config")
def auth_config() -> dict[str, Any]:
    settings = get_settings()
    return {
        "google_sso_enabled": settings.google_sso_enabled,
        "personas": get_sso_personas(),
    }


@app.post("/api/auth/sso/demo-login")
def demo_sso_login(payload: DemoLoginRequest, response: Response) -> dict[str, Any]:
    user, token = authenticate_demo_sso(payload.email)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=get_settings().session_expire_hours * 3600,
    )
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.get("/api/auth/google/login")
def google_login():
    return RedirectResponse(url=build_google_auth_url())


@app.get("/api/auth/google/callback")
async def google_callback(code: str, state: str):
    _user, token = await exchange_google_code(code, state)
    redirect = RedirectResponse(url="/")
    redirect.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=get_settings().session_expire_hours * 3600,
    )
    return redirect


@app.get("/api/auth/me")
def auth_me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": user}


@app.post("/api/auth/logout")
def auth_logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Chat + Live SSE Pipeline Streaming
# ---------------------------------------------------------------------------

def _validate_chat_provider(payload: ChatRequest) -> None:
    try:
        validate_provider_selection(payload.provider, payload.model)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.post("/api/chat")
def chat_endpoint(payload: ChatRequest, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    _validate_chat_provider(payload)
    brain = get_brain()
    return brain.run_chat(
        query=payload.message,
        user=user,
        thread_id=payload.thread_id,
        provider=payload.provider,
        model=payload.model,
    )


@app.post("/api/chat/stream")
async def chat_stream_endpoint(payload: ChatRequest, user: dict[str, Any] = Depends(get_current_user)):
    """Server-Sent Events endpoint emitting real-time execution steps + final result."""
    _validate_chat_provider(payload)

    async def event_gen():
        def sse(event_type: str, data: Any) -> str:
            return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"

        yield sse("stage", {"node": "guardrail", "state": "running", "label": "Inspecting prompt for injection & PII..."})
        await asyncio.sleep(0.05)

        try:
            result = await asyncio.to_thread(
                get_brain().run_chat,
                payload.message,
                user,
                payload.thread_id,
                payload.provider,
                payload.model,
            )
        except Exception as exc:
            logger.exception("Chat execution failed")
            yield sse("error", {"detail": str(exc)})
            return

        # Emit observed spans cleanly so the live architecture graph animates real execution!
        for sp in result.get("trace", {}).get("spans", []):
            yield sse("span", sp)
            await asyncio.sleep(0.08)

        yield sse("result", result)
        yield sse("done", {"status": result.get("status", "COMPLETED")})

    return StreamingResponse(event_gen(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
# HITL Approvals (RBAC Protected: Manager or Admin required to Decide!)
# ---------------------------------------------------------------------------

@app.get("/api/hitl/pending")
def list_hitl_items(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM pending_hitl ORDER BY created_at DESC LIMIT 30").fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d.pop("payload_json", "{}"))
        items.append(d)
    return {
        "can_approve": user["role"] in ("manager", "admin"),
        "user_role": user["role"],
        "items": items,
    }


@app.post("/api/hitl/decide")
def decide_hitl(
    payload: HITLDecisionRequest,
    approver: dict[str, Any] = Depends(require_roles("manager", "admin")),
) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM pending_hitl WHERE thread_id = ? AND status = 'PENDING'",
            (payload.thread_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"No pending HITL interrupt found for thread '{payload.thread_id}'.")

    return get_brain().resume_hitl(
        thread_id=payload.thread_id,
        decision=payload.decision,
        approver=approver,
        comment=payload.comment,
    )


# ---------------------------------------------------------------------------
# Live Enterprise Workspace Snapshot (SQLite + MCP Data Explorer)
# ---------------------------------------------------------------------------

@app.get("/api/workspace/snapshot")
def workspace_snapshot(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    emp_id = user["employee_id"]
    return {
        "employee_id": emp_id,
        "leave_balance": _get_leave_balance(emp_id),
        "leave_requests": _list_leave_requests(emp_id),
        "it_services": _get_it_service_status(),
        "it_tickets": _list_it_tickets(),
        "expenses": _list_expenses(),
    }


# ---------------------------------------------------------------------------
# Knowledge Base & Hybrid RAG Inspector
# ---------------------------------------------------------------------------

@app.get("/api/kb/docs")
def kb_docs(_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    rag = get_rag_engine()
    return {
        "embedding_backend": rag.embedder.backend_name,
        "total_chunks": len(rag.chunks),
        "documents": rag.list_documents(),
    }


@app.get("/api/kb/search")
def kb_search(
    q: str = Query(..., min_length=1),
    department: str | None = None,
    top_k: int = Query(4, ge=1, le=10),
    _user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    rag = get_rag_engine()
    return {
        "query": q,
        "department": department,
        "results": rag.search(q, top_k=top_k, department=department or None),
    }


@app.post("/api/kb/upload")
def kb_upload(
    payload: KBUploadRequest,
    admin: dict[str, Any] = Depends(require_roles("admin", "manager")),
) -> dict[str, Any]:
    rag = get_rag_engine()
    res = rag.add_document(payload.filename, payload.title, payload.department, payload.content)
    log_audit(admin["email"], admin["role"], "KB_DOC_UPLOADED", res["doc_id"], "SUCCESS", {"department": payload.department})
    return res


# ---------------------------------------------------------------------------
# Admin, Observability, MCP Catalog & Evaluations
# ---------------------------------------------------------------------------

@app.get("/api/admin/observability")
def admin_observability(_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return get_observability_summary()


@app.get("/api/admin/audit-logs")
def admin_audit_logs(_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 50").fetchall()
    logs = []
    for r in rows:
        d = dict(r)
        d["details"] = json.loads(d.pop("details_json", "{}"))
        logs.append(d)
    return {"logs": logs}


@app.get("/api/admin/mcp-tools")
def admin_mcp_tools(_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"tools": get_mcp_tool_catalog()}


@app.post("/api/evals/run")
async def trigger_evals(
    limit: int = Query(15, ge=3, le=15),
    user: dict[str, Any] = Depends(require_roles("manager", "admin")),
) -> dict[str, Any]:
    from evals.run_evals import run_golden_eval_suite

    report = await asyncio.to_thread(run_golden_eval_suite, limit=limit, use_llm_judge=True)
    log_audit(
        user["email"],
        user["role"],
        "EVAL_SUITE_RUN",
        report["run_id"],
        "SUCCESS",
        {"pass_rate": report["pass_rate"], "cases": report["total_cases"]},
    )
    return report


# ---------------------------------------------------------------------------
# Static Frontend SPA
# ---------------------------------------------------------------------------

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index():
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        return {"message": "AskCorp API is running. Frontend assets not found."}
    return FileResponse(str(index_file))
