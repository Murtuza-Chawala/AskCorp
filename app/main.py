"""AskCorp FastAPI Backend — REST + SSE Streaming + SSO/RBAC + HITL + Admin & Eval APIs."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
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
from app.graph.workflow import RequestConflict, can_review, get_brain, span_listener
from app.llm.router import list_provider_status, validate_provider_selection
from app.observability.telemetry import get_observability_summary
from app.rag.engine import get_rag_engine
from mcp_server.server import (
    _get_it_service_status,
    _get_leave_balance,
    _list_expenses,
    _list_it_tickets,
    _list_leave_requests,
    _validate_expense_policy,
    get_mcp_tool_catalog,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("askcorp.api")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    rag = get_rag_engine()
    rag_stats = {"chunks": len(rag.chunks), "backend": rag.embedder.backend_name}
    logger.info("AskCorp initialized | DB ready | RAG indexed: %s", rag_stats)
    yield


app = FastAPI(
    title="AskCorp",
    version="1.0.0",
    description="Search policies, check employee records and review leave and expense requests.",
    lifespan=lifespan,
)

@app.exception_handler(RequestConflict)
async def conflict_handler(_request, exc: RequestConflict):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------

class DemoLoginRequest(BaseModel):
    email: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    thread_id: str | None = Field(None, pattern=r"^[A-Za-z0-9_.:-]{1,100}$")
    provider: str | None = None
    model: str | None = None


class HITLDecisionRequest(BaseModel):
    thread_id: str
    decision: Literal["approve", "reject"]
    comment: str = Field("", max_length=500)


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
        events = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def run():
            token = span_listener.set(lambda span: loop.call_soon_threadsafe(events.put_nowait, span))
            try:
                return get_brain().run_chat(payload.message, user, payload.thread_id, payload.provider, payload.model)
            finally:
                span_listener.reset(token)
                loop.call_soon_threadsafe(events.put_nowait, None)

        task = asyncio.create_task(asyncio.to_thread(run))
        try:
            while (span := await events.get()) is not None:
                yield sse("span", span)
            result = await task
        except RequestConflict as exc:
            yield sse("error", {"detail": str(exc)})
            return
        except Exception:
            logger.exception("Chat execution failed")
            yield sse("error", {"detail": "Request interrupted. Check your workspace before retrying."})
            return
        finally:
            if not task.done():
                task.cancel()

        yield sse("result", result)
        yield sse("done", {"status": result.get("status", "COMPLETED")})

    return StreamingResponse(event_gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------------------
# HITL Approvals (RBAC Protected: Manager or Admin required to Decide!)
# ---------------------------------------------------------------------------

@app.get("/api/hitl/pending")
def list_hitl_items(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM pending_hitl WHERE requested_by = ? OR ?
               ORDER BY status = 'PENDING' DESC, created_at DESC, rowid DESC LIMIT 30""",
            (user["email"], user["role"] in ("manager", "admin")),
        ).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d.pop("payload_json", "{}"))
        d["can_decide"] = can_review(user, d["requested_by"], d["payload"])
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

    try:
        return get_brain().resume_hitl(
            thread_id=payload.thread_id,
            decision=payload.decision,
            approver=approver,
            comment=payload.comment,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None


@app.get("/api/expenses/preview")
def expense_preview(
    category: Literal["Client Meals", "Team Offsite", "Travel", "Software / Learning", "Home Office"],
    amount: Decimal = Query(gt=0, le=999999999, decimal_places=2),
    _user: dict = Depends(get_current_user),
):
    return _validate_expense_policy(category, float(amount))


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
        "it_tickets": _list_it_tickets(emp_id),
        "expenses": _list_expenses(emp_id),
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
def admin_observability(_user: dict[str, Any] = Depends(require_roles("manager", "admin"))) -> dict[str, Any]:
    return get_observability_summary()


@app.get("/api/admin/audit-logs")
def admin_audit_logs(_user: dict[str, Any] = Depends(require_roles("manager", "admin"))) -> dict[str, Any]:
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
    mode: Literal["local", "configured"] = "local",
    user: dict[str, Any] = Depends(require_roles("manager", "admin")),
) -> dict[str, Any]:
    from evals.run_evals import run_golden_eval_suite

    if mode == "configured" and not get_settings().configured_models:
        raise HTTPException(status_code=400, detail="Configure a model before requesting a model evaluation.")
    report = await asyncio.to_thread(
        run_golden_eval_suite, limit=limit, provider=mode, use_llm_judge=mode == "configured"
    )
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
