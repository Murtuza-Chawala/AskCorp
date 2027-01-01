"""Observability: Native Langfuse Cloud Callback + Built-in SQLite Trace Explorer.

Gives Murtuz two layers of production AI observability:
  1. Langfuse Cloud (`langfuse.langchain.CallbackHandler`) — plugs in with 2 free env keys
     (`LANGFUSE_PUBLIC_KEY` + `LANGFUSE_SECRET_KEY`).
  2. Always-on Local Trace Store (`traces` table in SQLite) — records every graph run's
     trace ID, node-by-node span waterfall, latency ms, tokens, guardrail triggers, routing
     agents, and HITL pauses so the Admin Dashboard displays rich live telemetry out of the box!
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.database import get_conn, utc_now

logger = logging.getLogger(__name__)


def get_langfuse_callback(user_email: str, session_id: str) -> tuple[list[Any], dict[str, Any], bool]:
    """Return LangChain callbacks + Langfuse metadata when Langfuse keys are configured."""
    settings = get_settings()
    if not settings.langfuse_enabled:
        return [], {}, False
    try:
        from langfuse.langchain import CallbackHandler

        handler = CallbackHandler()
        metadata = {
            "langfuse_user_id": user_email,
            "langfuse_session_id": session_id,
            "langfuse_tags": ["askcorp", "langgraph", settings.app_env],
        }
        return [handler], metadata, True
    except Exception as exc:
        logger.warning("Langfuse CallbackHandler initialization skipped: %s", exc)
        return [], {}, False


@dataclass
class SpanRecord:
    node: str
    status: str
    latency_ms: int
    details: dict[str, Any] = field(default_factory=dict)


class TraceRecorder:
    """Lightweight per-request span recorder persisted into SQLite `traces`."""

    def __init__(self, thread_id: str, user_email: str, user_role: str, query: str) -> None:
        self.trace_id = f"tr-{uuid.uuid4().hex[:10]}"
        self.thread_id = thread_id
        self.user_email = user_email
        self.user_role = user_role
        self.query = query
        self._start = time.perf_counter()
        self.spans: list[SpanRecord] = []
        self.provider = get_settings().effective_provider
        self.model = get_settings().default_model_for(self.provider)
        self.route_agents: list[str] = []
        self.guardrail_status = "PASS"
        self.hitl_triggered = False
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.estimated_cost_usd = 0.0
        self.langfuse_synced = False

    def add_span(self, node: str, status: str, latency_ms: int, details: dict[str, Any] | None = None) -> None:
        self.spans.append(SpanRecord(node=node, status=status, latency_ms=latency_ms, details=details or {}))

    def add_tokens(self, prompt_tokens: int, completion_tokens: int, provider: str, model: str, cost: float = 0.0) -> None:
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.provider = provider
        self.model = model
        self.estimated_cost_usd += cost

    def save(self) -> dict[str, Any]:
        total_ms = int((time.perf_counter() - self._start) * 1000)
        spans_payload = [
            {"node": s.node, "status": s.status, "latency_ms": s.latency_ms, "details": s.details}
            for s in self.spans
        ]
        now = utc_now()
        with get_conn() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO traces
                   (trace_id, thread_id, user_email, user_role, query, provider, model,
                    route_agents, guardrail_status, hitl_triggered, total_latency_ms,
                    prompt_tokens, completion_tokens, estimated_cost_usd, spans_json,
                    langfuse_synced, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.trace_id,
                    self.thread_id,
                    self.user_email,
                    self.user_role,
                    self.query[:500],
                    self.provider,
                    self.model,
                    ",".join(self.route_agents) or "none",
                    self.guardrail_status,
                    1 if self.hitl_triggered else 0,
                    total_ms,
                    self.prompt_tokens,
                    self.completion_tokens,
                    round(self.estimated_cost_usd, 6),
                    json.dumps(spans_payload),
                    1 if self.langfuse_synced else 0,
                    now,
                ),
            )
        return {
            "trace_id": self.trace_id,
            "total_latency_ms": total_ms,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "provider": self.provider,
            "model": self.model,
            "route_agents": self.route_agents,
            "guardrail_status": self.guardrail_status,
            "hitl_triggered": self.hitl_triggered,
            "langfuse_synced": self.langfuse_synced,
            "spans": spans_payload,
        }


def get_observability_summary() -> dict[str, Any]:
    with get_conn() as conn:
        totals = conn.execute(
            """SELECT COUNT(*) AS total_traces,
                      COALESCE(AVG(total_latency_ms), 0) AS avg_latency_ms,
                      COALESCE(SUM(prompt_tokens + completion_tokens), 0) AS total_tokens,
                      COALESCE(SUM(estimated_cost_usd), 0) AS total_cost,
                      COALESCE(SUM(CASE WHEN guardrail_status = 'BLOCKED' THEN 1 ELSE 0 END), 0) AS blocked_count,
                      COALESCE(SUM(CASE WHEN guardrail_status = 'PII_REDACTED' THEN 1 ELSE 0 END), 0) AS pii_redacted_count,
                      COALESCE(SUM(hitl_triggered), 0) AS hitl_count
               FROM traces"""
        ).fetchone()
        recent = conn.execute("SELECT * FROM traces ORDER BY created_at DESC LIMIT 25").fetchall()
        pending_hitl = conn.execute("SELECT COUNT(*) FROM pending_hitl WHERE status = 'PENDING'").fetchone()[0]
        latest_eval = conn.execute("SELECT * FROM eval_runs ORDER BY created_at DESC LIMIT 1").fetchone()

    trace_rows = []
    for r in recent:
        d = dict(r)
        d["spans"] = json.loads(d.pop("spans_json", "[]"))
        trace_rows.append(d)

    eval_summary = None
    if latest_eval:
        ed = dict(latest_eval)
        ed["details"] = json.loads(ed.pop("details_json", "[]"))
        if ed["avg_groundedness"] == 0:
            ed["avg_groundedness"] = None
        eval_summary = ed

    return {
        "langfuse_cloud_enabled": get_settings().langfuse_enabled,
        "kpis": {
            "total_traces": totals["total_traces"],
            "avg_latency_ms": round(float(totals["avg_latency_ms"]), 1),
            "total_tokens": totals["total_tokens"],
            "blocked_injections": totals["blocked_count"],
            "pii_redactions": totals["pii_redacted_count"],
            "hitl_pauses": totals["hitl_count"],
            "pending_approvals": pending_hitl,
            "estimated_cost_usd": round(float(totals["total_cost"]), 6),
        },
        "recent_traces": trace_rows,
        "latest_eval": eval_summary,
    }
