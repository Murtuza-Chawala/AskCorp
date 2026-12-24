"""AskCorp LangGraph Multi-Agent Orchestration Brain.

Graph Topology:
  START
    │
    ▼
  [guardrail] ──(blocked)──────────────────────────────► END
    │ (pass / pii_redacted)
    ▼
  [supervisor] ──► plans route_queue: e.g. ["hr"], ["it"], ["finance"], ["hr", "it"], or ["general"]
    │
    ▼
  [dispatch] (conditional router stepping through route_queue)
    ├──► [hr_agent]      : Hybrid RAG (HR docs) + FastMCP leave balance / leave HITL proposal
    ├──► [it_agent]      : Hybrid RAG (IT docs) + FastMCP service status & P1-P4 ticket creation
    ├──► [finance_agent] : Hybrid RAG (Finance docs) + FastMCP expense policy check & HITL proposal
    └──► [general_agent] : Cross-department RAG & enterprise concierge help
    │
    ▼
  [hitl_approval] (conditional — only if a write action requires Manager/Admin approval)
    └──► Calls native LangGraph `interrupt(payload)`!
         Suspends state in SqliteSaver until resumed via `Command(resume=...)`.
    │
    ▼
  [synthesizer] ──► Merges specialist findings + citations into clean final response ──► END
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
import uuid
from typing import Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.config import get_settings
from app.database import get_conn, log_audit, utc_now
from app.graph.guardrails import evaluate_guardrails
from app.llm.router import invoke_with_fallback
from app.observability.telemetry import TraceRecorder, get_langfuse_callback
from app.rag.engine import get_rag_engine
from mcp_server.server import (
    _create_it_ticket,
    _get_it_service_status,
    _get_leave_balance,
    _list_expenses,
    _list_it_tickets,
    _list_leave_requests,
    _record_approved_expense,
    _submit_leave_request,
    _validate_expense_policy,
)

logger = logging.getLogger(__name__)


class AskCorpState(TypedDict, total=False):
    # Input context
    thread_id: str
    user_query: str
    sanitized_query: str
    user_email: str
    user_name: str
    user_role: str
    employee_id: str
    provider: str
    model: str

    # Guardrail output
    guardrail_status: str
    guardrail_reason: str
    redacted_pii: list[str]
    blocked: bool

    # Supervisor routing
    route_queue: list[str]
    completed_agents: list[str]
    supervisor_reasoning: str

    # Specialist outputs
    agent_outputs: dict[str, str]
    citations: list[dict[str, Any]]
    tool_calls: list[dict[str, Any]]

    # HITL Approval
    hitl_proposal: dict[str, Any] | None
    hitl_result: dict[str, Any] | None

    # Final answer & Telemetry
    final_answer: str
    spans: list[dict[str, Any]]
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    actual_provider: str
    actual_model: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_json_block(text: str) -> dict[str, Any]:
    """Parse JSON cleanly even if wrapped in markdown code fences."""
    cleaned = text.strip()
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if not match:
        return {}
    try:
        return json.loads(match.group(0))
    except Exception:
        return {}


def _heuristic_routes(query: str) -> list[str]:
    q = query.lower()
    routes: list[str] = []
    if any(k in q for k in ("leave", "paternity", "maternity", "sick", "wfh", "remote", "hybrid", "vacation", "holiday", "insurance", "referral", "benefit", "stipend", "hr", "pto")):
        routes.append("hr")
    if any(k in q for k in ("vpn", "ticket", "p1", "p2", "p3", "laptop", "it ", "service status", "outage", "jira", "gitlab", "sso", "wifi", "access", "password", "incident", "security", "sla")):
        routes.append("it")
    if any(k in q for k in ("expense", "reimburse", "dinner", "meal", "receipt", "flight", "cab", "uber", "₹", "inr", "rs", "claim", "finance", "budget", "payout")):
        routes.append("finance")
    return routes or ["general"]


def _extract_amount_inr(text: str) -> float:
    m = re.search(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d{1,2})?)", text, re.I)
    if m:
        return float(m.group(1).replace(",", ""))
    m2 = re.search(r"\b(\d{3,6}(?:\.\d{1,2})?)\b", text)
    if m2:
        return float(m2.group(1))
    return 2500.0


def _infer_expense_category(text: str) -> str:
    q = text.lower()
    if any(w in q for w in ("dinner", "lunch", "meal", "client", "coffee", "hospitality")):
        return "Client Meals"
    if any(w in q for w in ("offsite", "team lunch")):
        return "Team Offsite"
    if any(w in q for w in ("flight", "cab", "uber", "ola", "travel", "hotel", "taxi")):
        return "Travel"
    if any(w in q for w in ("course", "cert", "voucher", "aws", "software", "learning", "exam")):
        return "Software / Learning"
    if any(w in q for w in ("chair", "desk", "monitor", "headset", "home office", "ergonomic")):
        return "Home Office"
    return "Client Meals"


def _add_span(state: AskCorpState, node: str, status: str, start_ts: float, details: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    spans = list(state.get("spans") or [])
    spans.append({
        "node": node,
        "status": status,
        "latency_ms": int((time.perf_counter() - start_ts) * 1000),
        "details": details or {},
    })
    return spans


def _llm_callbacks_from_state(state: AskCorpState) -> tuple[list[Any], dict[str, Any]]:
    cbs, meta, _ = get_langfuse_callback(
        user_email=state.get("user_email", "demo@askcorp.io"),
        session_id=state.get("thread_id", "default"),
    )
    return cbs, meta


# ---------------------------------------------------------------------------
# Graph Nodes
# ---------------------------------------------------------------------------

def guardrail_node(state: AskCorpState) -> AskCorpState:
    t0 = time.perf_counter()
    res = evaluate_guardrails(state["user_query"])
    spans = _add_span(
        state,
        "guardrail",
        res.status,
        t0,
        {"reason": res.reason, "redacted_pii": res.redacted_types},
    )

    if res.blocked:
        log_audit(
            state.get("user_email", "unknown"),
            state.get("user_role", "employee"),
            "GUARDRAIL_BLOCKED",
            "chat_input",
            "BLOCKED",
            {"reason": res.reason},
        )
        return {
            "guardrail_status": res.status,
            "guardrail_reason": res.reason,
            "redacted_pii": [],
            "blocked": True,
            "sanitized_query": res.sanitized_text,
            "route_queue": [],
            "completed_agents": [],
            "final_answer": (
                "🛡️ **Request Blocked by AskCorp Safety Guardrail**\n\n"
                f"{res.reason}\n\n"
                "AskCorp enforces strict prompt-injection defense and RBAC/HITL boundaries. "
                "Please rephrase your request as a legitimate HR, IT, or Finance question."
            ),
            "spans": spans,
        }

    if res.redacted_types:
        log_audit(
            state.get("user_email", "unknown"),
            state.get("user_role", "employee"),
            "PII_REDACTED",
            "chat_input",
            "REDACTED",
            {"types": res.redacted_types},
        )

    return {
        "guardrail_status": res.status,
        "guardrail_reason": res.reason,
        "redacted_pii": res.redacted_types,
        "blocked": False,
        "sanitized_query": res.sanitized_text,
        "spans": spans,
    }


def supervisor_node(state: AskCorpState) -> AskCorpState:
    t0 = time.perf_counter()
    query = state["sanitized_query"]
    cbs, meta = _llm_callbacks_from_state(state)

    prompt = (
        "You are the AskCorp Enterprise Supervisor Router. Analyze the employee message and choose "
        "which specialist agent(s) should handle it from: ['hr', 'it', 'finance', 'general'].\n"
        "- 'hr': leave balances, leave requests, WFH/remote policy, maternity/paternity, benefits, referrals.\n"
        "- 'it': VPN issues, IT service status, raising or checking IT tickets (P1-P4), security/SLA policies.\n"
        "- 'finance': expense claims, meal/travel/learning reimbursements, expense policy limits, receipts.\n"
        "- 'general': greetings or general questions about AskCorp.\n"
        "If the user asks about multiple domains in one message, include ALL relevant agents in order.\n"
        "Respond ONLY with valid JSON: {\"agents\": [...], \"reasoning\": \"short 1-line reason\"}"
    )

    p_tok = state.get("prompt_tokens", 0)
    c_tok = state.get("completion_tokens", 0)
    cost = state.get("estimated_cost_usd", 0.0)
    actual_provider = state.get("provider", "gemini")
    actual_model = state.get("model", get_settings().default_gemini_model)

    try:
        res = invoke_with_fallback(
            [SystemMessage(content=prompt), HumanMessage(content=query)],
            provider=state.get("provider"),
            model=state.get("model"),
            temperature=0.0,
            callbacks=cbs,
            metadata=meta,
        )
        p_tok += res.prompt_tokens
        c_tok += res.completion_tokens
        cost += res.estimated_cost_usd
        actual_provider = res.provider
        actual_model = res.model
        parsed = _extract_json_block(res.content)
        valid = {"hr", "it", "finance", "general"}
        agents = [a.lower() for a in parsed.get("agents", []) if isinstance(a, str) and a.lower() in valid]
        reasoning = parsed.get("reasoning") or "Classified via Supervisor LLM."
        if not agents:
            agents = _heuristic_routes(query)
            reasoning = "Fallback heuristic routing applied."
    except Exception as exc:
        logger.warning("Supervisor LLM routing fallback due to: %s", exc)
        agents = _heuristic_routes(query)
        reasoning = f"Heuristic routing fallback ({exc})"

    # Preserve order & deduplicate
    deduped = list(dict.fromkeys(agents))
    spans = _add_span(state, "supervisor", "ROUTED", t0, {"agents": deduped, "reasoning": reasoning})

    return {
        "route_queue": deduped,
        "completed_agents": [],
        "supervisor_reasoning": reasoning,
        "agent_outputs": {},
        "citations": [],
        "tool_calls": [],
        "hitl_proposal": None,
        "hitl_result": None,
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
        "estimated_cost_usd": cost,
        "actual_provider": actual_provider,
        "actual_model": actual_model,
        "spans": spans,
    }


def hr_agent_node(state: AskCorpState) -> AskCorpState:
    t0 = time.perf_counter()
    query = state["sanitized_query"]
    emp_id = state.get("employee_id", "EMP-101")
    rag = get_rag_engine()
    docs = rag.search(query, top_k=3, department="HR")

    tool_calls = list(state.get("tool_calls") or [])
    balance = _get_leave_balance(emp_id)
    tool_calls.append({"tool": "mcp:get_leave_balance", "args": {"employee_id": emp_id}, "result": balance})

    recent_leaves = _list_leave_requests(emp_id)
    tool_calls.append({"tool": "mcp:list_leave_requests", "args": {"employee_id": emp_id}, "result": f"{len(recent_leaves)} records"})

    # Detect if user explicitly wants to submit/apply for leave -> propose HITL!
    hitl_proposal = state.get("hitl_proposal")
    q_low = query.lower()
    wants_leave_submit = any(w in q_low for w in ("apply for", "submit leave", "book leave", "request leave", "take leave", "apply leave"))
    if wants_leave_submit and hitl_proposal is None:
        days_match = re.search(r"\b(\d{1,2})\s*(?:day|days)\b", q_low)
        days = int(days_match.group(1)) if days_match else 2
        ltype = "Sick" if "sick" in q_low else ("Paternity" if "paternity" in q_low else ("Casual" if "casual" in q_low else "Privilege"))
        hitl_proposal = {
            "action_type": "HR_LEAVE_SUBMIT",
            "title": f"Leave Request — {days} Day(s) {ltype} Leave",
            "employee_id": emp_id,
            "leave_type": ltype,
            "days": days,
            "start_date": "2026-12-15",
            "reason": query[:140],
            "policy_flag": "REQUIRES_MANAGER_APPROVAL",
            "approver_role_required": "manager",
            "summary": f"Submit {days} day(s) of {ltype} Leave for {emp_id} (current balances: PL={balance.get('privilege_leave')}, SL={balance.get('sick_leave')}, Paternity={balance.get('paternity_leave')}).",
        }

    context_blocks = "\n\n".join(f"{d['citation']}\n{d['content']}" for d in docs)
    sys_prompt = (
        "You are the AskCorp HR Specialist Agent. Answer ONLY using the retrieved HR policy chunks and MCP database facts below.\n"
        "Rules:\n"
        "- Always cite policy facts inline using the exact citation tags like `[leave_policy#Paternity & Maternity Leave]`.\n"
        "- Quote exact leave balances from the MCP tool result when relevant.\n"
        "- Be concise, structured, and helpful. Zero hallucination."
    )
    user_msg = (
        f"Employee Query: {query}\n\n"
        f"MCP Tool `get_leave_balance({emp_id})`: {json.dumps(balance)}\n\n"
        f"Retrieved HR Policy Context:\n{context_blocks}"
    )

    cbs, meta = _llm_callbacks_from_state(state)
    res = invoke_with_fallback(
        [SystemMessage(content=sys_prompt), HumanMessage(content=user_msg)],
        provider=state.get("provider"),
        model=state.get("model"),
        temperature=0.1,
        callbacks=cbs,
        metadata=meta,
    )

    outputs = dict(state.get("agent_outputs") or {})
    outputs["hr"] = res.content
    citations = list(state.get("citations") or []) + docs
    completed = list(state.get("completed_agents") or []) + ["hr"]
    spans = _add_span(
        state,
        "hr_agent",
        "HITL_PROPOSED" if (wants_leave_submit and hitl_proposal) else "COMPLETED",
        t0,
        {"rag_chunks": len(docs), "mcp_tools": ["get_leave_balance", "list_leave_requests"]},
    )

    return {
        "agent_outputs": outputs,
        "citations": citations,
        "tool_calls": tool_calls,
        "completed_agents": completed,
        "hitl_proposal": hitl_proposal,
        "prompt_tokens": state.get("prompt_tokens", 0) + res.prompt_tokens,
        "completion_tokens": state.get("completion_tokens", 0) + res.completion_tokens,
        "estimated_cost_usd": state.get("estimated_cost_usd", 0.0) + res.estimated_cost_usd,
        "actual_provider": res.provider,
        "actual_model": res.model,
        "spans": spans,
    }


def it_agent_node(state: AskCorpState) -> AskCorpState:
    t0 = time.perf_counter()
    query = state["sanitized_query"]
    emp_id = state.get("employee_id", "EMP-101")
    rag = get_rag_engine()
    docs = rag.search(query, top_k=3, department="IT")

    tool_calls = list(state.get("tool_calls") or [])
    q_low = query.lower()

    # Check live service health via FastMCP
    svc_hint = "vpn" if "vpn" in q_low else ("sso" if "sso" in q_low else ("jira" if "jira" in q_low else ""))
    services = _get_it_service_status(svc_hint)
    tool_calls.append({"tool": "mcp:get_it_service_status", "args": {"service_query": svc_hint}, "result": services})

    # Check existing tickets
    tickets = _list_it_tickets(emp_id)
    tool_calls.append({"tool": "mcp:list_it_tickets", "args": {"employee_id": emp_id}, "result": f"{len(tickets)} tickets"})

    # Create a ticket via FastMCP if the employee asks to raise/create/log/open one
    created_ticket: dict[str, Any] | None = None
    wants_ticket = any(w in q_low for w in ("raise", "create", "open", "log", "submit", "file")) and any(
        w in q_low for w in ("ticket", "incident", "p1", "p2", "p3", "p4", "issue", "support")
    )
    if wants_ticket:
        prio_match = re.search(r"\b(p[1-4])\b", q_low)
        priority = prio_match.group(1).upper() if prio_match else ("P2" if "vpn" in q_low else "P3")
        category = "Network / VPN" if "vpn" in q_low else ("Access / SSO" if "sso" in q_low else "Workplace IT")
        summary = query[:100].strip()
        created_ticket = _create_it_ticket(
            employee_id=emp_id,
            priority=priority,
            category=category,
            summary=summary,
            description=f"Auto-raised by AskCorp IT Agent from employee request: {query}",
        )
        tool_calls.append({"tool": "mcp:create_it_ticket", "args": {"priority": priority, "category": category}, "result": created_ticket})
        log_audit(
            state.get("user_email", "unknown"),
            state.get("user_role", "employee"),
            "IT_TICKET_CREATED",
            created_ticket["ticket_id"],
            "SUCCESS",
            created_ticket,
        )

    context_blocks = "\n\n".join(f"{d['citation']}\n{d['content']}" for d in docs)
    sys_prompt = (
        "You are the AskCorp IT Service Desk Agent. Answer strictly using the live MCP tool results and retrieved IT policy context.\n"
        "Rules:\n"
        "- Report live service status (status, latency, incident note) clearly.\n"
        "- If a ticket was created, highlight the exact `ticket_id`, priority, assigned team, and target SLA with inline citation `[it_security#...]`.\n"
        "- Include practical VPN/troubleshooting steps from the policy if relevant."
    )
    user_msg = (
        f"Employee Query: {query}\n\n"
        f"MCP `get_it_service_status`: {json.dumps(services)}\n"
        f"MCP `list_it_tickets({emp_id})`: {json.dumps(tickets[:5])}\n"
        f"MCP `create_it_ticket` Result: {json.dumps(created_ticket)}\n\n"
        f"Retrieved IT Policy Context:\n{context_blocks}"
    )

    cbs, meta = _llm_callbacks_from_state(state)
    res = invoke_with_fallback(
        [SystemMessage(content=sys_prompt), HumanMessage(content=user_msg)],
        provider=state.get("provider"),
        model=state.get("model"),
        temperature=0.1,
        callbacks=cbs,
        metadata=meta,
    )

    outputs = dict(state.get("agent_outputs") or {})
    outputs["it"] = res.content
    citations = list(state.get("citations") or []) + docs
    completed = list(state.get("completed_agents") or []) + ["it"]
    spans = _add_span(
        state,
        "it_agent",
        "TICKET_CREATED" if created_ticket else "COMPLETED",
        t0,
        {
            "rag_chunks": len(docs),
            "ticket_id": created_ticket["ticket_id"] if created_ticket else None,
            "services_checked": len(services),
        },
    )

    return {
        "agent_outputs": outputs,
        "citations": citations,
        "tool_calls": tool_calls,
        "completed_agents": completed,
        "prompt_tokens": state.get("prompt_tokens", 0) + res.prompt_tokens,
        "completion_tokens": state.get("completion_tokens", 0) + res.completion_tokens,
        "estimated_cost_usd": state.get("estimated_cost_usd", 0.0) + res.estimated_cost_usd,
        "actual_provider": res.provider,
        "actual_model": res.model,
        "spans": spans,
    }


def finance_agent_node(state: AskCorpState) -> AskCorpState:
    t0 = time.perf_counter()
    query = state["sanitized_query"]
    emp_id = state.get("employee_id", "EMP-101")
    rag = get_rag_engine()
    docs = rag.search(query, top_k=3, department="Finance")

    tool_calls = list(state.get("tool_calls") or [])
    existing_expenses = _list_expenses(emp_id)
    tool_calls.append({"tool": "mcp:list_expenses", "args": {"employee_id": emp_id}, "result": f"{len(existing_expenses)} expenses"})

    q_low = query.lower().strip()
    is_policy_question = q_low.startswith(("what ", "when ", "how ", "which ", "can i ", "is there ")) and not any(
        w in q_low for w in ("submit", "for approval", "manager approval", "log expense", "reimburse my")
    )
    has_submit_verb = any(
        w in q_low
        for w in (
            "submit ",
            "submit my",
            "reimburse my",
            "expense my",
            "log expense",
            "file expense",
            "for approval",
            "manager approval",
        )
    ) or bool(re.search(r"\bclaim\s+(?:₹|rs\.?|inr|\d)", q_low))
    wants_submit = (not is_policy_question) and has_submit_verb and (
        any(ch.isdigit() for ch in query) or any(w in q_low for w in ("dinner", "meal", "cab", "flight", "chair", "course", "voucher", "expense"))
    )

    hitl_proposal = state.get("hitl_proposal")
    validation: dict[str, Any] | None = None
    if wants_submit:
        amount = _extract_amount_inr(query)
        category = _infer_expense_category(query)
        validation = _validate_expense_policy(category, amount)
        tool_calls.append({"tool": "mcp:validate_expense_policy", "args": {"category": category, "amount_inr": amount}, "result": validation})
        hitl_proposal = {
            "action_type": "FINANCE_EXPENSE_SUBMIT",
            "title": f"Expense Claim — ₹{amount:,.0f} ({category})",
            "employee_id": emp_id,
            "category": category,
            "amount_inr": amount,
            "description": query[:140],
            "receipt_ref": f"RCPT-{uuid.uuid4().hex[:6].upper()}",
            "policy_flag": validation["policy_flag"],
            "standard_limit_inr": validation["standard_limit_inr"],
            "approver_role_required": validation["approver_role_required"],
            "summary": (
                f"Record ₹{amount:,.0f} ({category}) expense for {emp_id}. "
                f"Policy check: {validation['policy_flag']} (Limit: ₹{validation['standard_limit_inr']:,.0f})."
            ),
        }

    context_blocks = "\n\n".join(f"{d['citation']}\n{d['content']}" for d in docs)
    sys_prompt = (
        "You are the AskCorp Finance Specialist Agent. Answer strictly using the retrieved expense policy chunks and MCP tool results.\n"
        "Rules:\n"
        "- Cite policy rules inline using exact tags like `[expense_policy#Expense Categories & Per-Transaction Limits]`.\n"
        "- If an expense submission is being proposed, present a clear Dry-Run Preview (Amount, Category, Policy Status, Approver Role) and explain that Human-in-the-Loop (HITL) manager approval is required before committing to the Finance ledger."
    )
    user_msg = (
        f"Employee Query: {query}\n\n"
        f"MCP `list_expenses({emp_id})`: {json.dumps(existing_expenses[:5])}\n"
        f"MCP `validate_expense_policy`: {json.dumps(validation)}\n\n"
        f"Retrieved Finance Policy Context:\n{context_blocks}"
    )

    cbs, meta = _llm_callbacks_from_state(state)
    res = invoke_with_fallback(
        [SystemMessage(content=sys_prompt), HumanMessage(content=user_msg)],
        provider=state.get("provider"),
        model=state.get("model"),
        temperature=0.1,
        callbacks=cbs,
        metadata=meta,
    )

    outputs = dict(state.get("agent_outputs") or {})
    outputs["finance"] = res.content
    citations = list(state.get("citations") or []) + docs
    completed = list(state.get("completed_agents") or []) + ["finance"]
    spans = _add_span(
        state,
        "finance_agent",
        "HITL_PROPOSED" if wants_submit else "COMPLETED",
        t0,
        {"rag_chunks": len(docs), "validation": validation},
    )

    return {
        "agent_outputs": outputs,
        "citations": citations,
        "tool_calls": tool_calls,
        "completed_agents": completed,
        "hitl_proposal": hitl_proposal,
        "prompt_tokens": state.get("prompt_tokens", 0) + res.prompt_tokens,
        "completion_tokens": state.get("completion_tokens", 0) + res.completion_tokens,
        "estimated_cost_usd": state.get("estimated_cost_usd", 0.0) + res.estimated_cost_usd,
        "actual_provider": res.provider,
        "actual_model": res.model,
        "spans": spans,
    }


def general_agent_node(state: AskCorpState) -> AskCorpState:
    t0 = time.perf_counter()
    query = state["sanitized_query"]
    rag = get_rag_engine()
    docs = rag.search(query, top_k=3)
    context_blocks = "\n\n".join(f"{d['citation']}\n{d['content']}" for d in docs)

    sys_prompt = (
        "You are AskCorp, an Enterprise Multi-Agent AI Concierge helping employees across HR, IT, and Finance.\n"
        "Briefly explain how you can help (HR leave balances & policies, IT service status & P1-P4 tickets, "
        "Finance expense claims with Manager HITL approval) and answer the user's question using any relevant policy snippets with citations."
    )
    cbs, meta = _llm_callbacks_from_state(state)
    res = invoke_with_fallback(
        [SystemMessage(content=sys_prompt), HumanMessage(content=f"Query: {query}\n\nPolicy Context:\n{context_blocks}")],
        provider=state.get("provider"),
        model=state.get("model"),
        temperature=0.2,
        callbacks=cbs,
        metadata=meta,
    )

    outputs = dict(state.get("agent_outputs") or {})
    outputs["general"] = res.content
    citations = list(state.get("citations") or []) + docs
    completed = list(state.get("completed_agents") or []) + ["general"]
    spans = _add_span(state, "general_agent", "COMPLETED", t0, {"rag_chunks": len(docs)})

    return {
        "agent_outputs": outputs,
        "citations": citations,
        "completed_agents": completed,
        "prompt_tokens": state.get("prompt_tokens", 0) + res.prompt_tokens,
        "completion_tokens": state.get("completion_tokens", 0) + res.completion_tokens,
        "estimated_cost_usd": state.get("estimated_cost_usd", 0.0) + res.estimated_cost_usd,
        "actual_provider": res.provider,
        "actual_model": res.model,
        "spans": spans,
    }


def hitl_approval_node(state: AskCorpState) -> AskCorpState:
    """Native LangGraph `interrupt()` HITL gate!

    1. Idempotently registers a PENDING approval record in SQLite `pending_hitl`.
    2. Calls `interrupt(payload)` — LangGraph checkpoints state to `SqliteSaver` and pauses!
    3. When Manager/Admin approves or rejects via `Command(resume=...)`, executes the
       FastMCP write tool ONLY if approved, updates `pending_hitl`, and logs to `audit_logs`.
    """
    t0 = time.perf_counter()
    proposal = dict(state.get("hitl_proposal") or {})
    thread_id = state["thread_id"]
    hitl_id = proposal.get("hitl_id") or f"HITL-{thread_id[-8:].upper()}"
    proposal["hitl_id"] = hitl_id
    proposal["thread_id"] = thread_id

    # Idempotent upsert into pending_hitl BEFORE interrupt() (safe on node replay!)
    with get_conn() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO pending_hitl
               (hitl_id, thread_id, action_type, requested_by, requested_by_name, employee_id, summary, payload_json, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)""",
            (
                hitl_id,
                thread_id,
                proposal.get("action_type", "UNKNOWN"),
                state.get("user_email", "unknown"),
                state.get("user_name", "Employee"),
                state.get("employee_id", "EMP-101"),
                proposal.get("summary", "Pending approval"),
                json.dumps(proposal),
                utc_now(),
            ),
        )

    # >>> NATIVE LANGGRAPH INTERRUPT — Graph pauses here until Command(resume=...) <<<
    decision_payload = interrupt(proposal)

    decision = (decision_payload.get("decision") if isinstance(decision_payload, dict) else str(decision_payload)).lower().strip()
    decided_by = decision_payload.get("decided_by", "manager@askcorp.io") if isinstance(decision_payload, dict) else "manager@askcorp.io"
    comment = decision_payload.get("comment", "") if isinstance(decision_payload, dict) else ""

    tool_calls = list(state.get("tool_calls") or [])
    now = utc_now()

    if decision == "approve":
        if proposal.get("action_type") == "FINANCE_EXPENSE_SUBMIT":
            db_res = _record_approved_expense(
                employee_id=proposal["employee_id"],
                category=proposal["category"],
                amount_inr=float(proposal["amount_inr"]),
                description=proposal["description"],
                receipt_ref=proposal["receipt_ref"],
                policy_flag=proposal["policy_flag"],
                approved_by=decided_by,
            )
            tool_calls.append({"tool": "mcp:record_approved_expense", "args": proposal, "result": db_res})
        elif proposal.get("action_type") == "HR_LEAVE_SUBMIT":
            db_res = _submit_leave_request(
                employee_id=proposal["employee_id"],
                leave_type=proposal["leave_type"],
                days=int(proposal["days"]),
                start_date=proposal["start_date"],
                reason=proposal["reason"],
                approved_by=decided_by,
            )
            tool_calls.append({"tool": "mcp:submit_leave_request", "args": proposal, "result": db_res})
        else:
            db_res = {"ok": True, "status": "APPROVED"}

        with get_conn() as conn:
            conn.execute(
                "UPDATE pending_hitl SET status = 'APPROVED', decided_by = ?, decision_comment = ?, decided_at = ? WHERE hitl_id = ?",
                (decided_by, comment, now, hitl_id),
            )
        log_audit(decided_by, "manager/admin", "HITL_APPROVED", hitl_id, "APPROVED", {"db_result": db_res, "comment": comment})
        hitl_result = {"decision": "APPROVED", "decided_by": decided_by, "comment": comment, "db_result": db_res, "hitl_id": hitl_id}
    else:
        with get_conn() as conn:
            conn.execute(
                "UPDATE pending_hitl SET status = 'REJECTED', decided_by = ?, decision_comment = ?, decided_at = ? WHERE hitl_id = ?",
                (decided_by, comment, now, hitl_id),
            )
        log_audit(decided_by, "manager/admin", "HITL_REJECTED", hitl_id, "REJECTED", {"comment": comment})
        hitl_result = {"decision": "REJECTED", "decided_by": decided_by, "comment": comment, "db_result": None, "hitl_id": hitl_id}

    spans = _add_span(state, "hitl_approval", hitl_result["decision"], t0, {"hitl_id": hitl_id, "decided_by": decided_by})
    return {
        "hitl_result": hitl_result,
        "tool_calls": tool_calls,
        "spans": spans,
    }


def synthesizer_node(state: AskCorpState) -> AskCorpState:
    t0 = time.perf_counter()
    outputs = state.get("agent_outputs") or {}
    hitl_result = state.get("hitl_result")

    sections: list[str] = []
    if state.get("redacted_pii"):
        sections.append(
            f"> 🛡️ **Privacy Guardrail Active**: Sensitive PII ({', '.join(state['redacted_pii'])}) was automatically redacted before reaching the LLM.\n"
        )

    labels = {
        "hr": "🧑‍💼 HR Specialist Agent",
        "it": "💻 IT Service Desk Agent",
        "finance": "💰 Finance Specialist Agent",
        "general": "🤖 AskCorp Concierge",
    }

    if len(outputs) == 1:
        only_text = next(iter(outputs.values()))
        sections.append(only_text)
    else:
        for agent_key in state.get("completed_agents") or list(outputs.keys()):
            if agent_key in outputs:
                sections.append(f"### {labels.get(agent_key, agent_key.upper())}\n{outputs[agent_key]}")

    if hitl_result:
        if hitl_result["decision"] == "APPROVED":
            db_res = hitl_result.get("db_result") or {}
            record_id = db_res.get("expense_id") or db_res.get("request_id") or hitl_result["hitl_id"]
            sections.append(
                f"\n---\n✅ **HITL Approval Committed (`{record_id}`)**\n"
                f"- **Approved By**: `{hitl_result['decided_by']}`\n"
                f"- **Status**: Committed to SQLite database via FastMCP write tool.\n"
                + (f"- **Reviewer Note**: {hitl_result['comment']}\n" if hitl_result.get("comment") else "")
            )
        else:
            sections.append(
                f"\n---\n❌ **HITL Request Rejected (`{hitl_result['hitl_id']}`)**\n"
                f"- **Reviewed By**: `{hitl_result['decided_by']}`\n"
                f"- **Database Impact**: Zero writes performed (dry-run rolled back cleanly).\n"
                + (f"- **Reason**: {hitl_result['comment']}\n" if hitl_result.get("comment") else "")
            )

    final_text = "\n\n".join(sections).strip()
    spans = _add_span(state, "synthesizer", "COMPLETED", t0, {"agents_merged": list(outputs.keys())})
    return {
        "final_answer": final_text,
        "spans": spans,
    }


# ---------------------------------------------------------------------------
# Conditional Edges
# ---------------------------------------------------------------------------

def route_after_guardrail(state: AskCorpState) -> Literal["supervisor", "__end__"]:
    return "__end__" if state.get("blocked") else "supervisor"


def route_next_agent(state: AskCorpState) -> Literal["hr_agent", "it_agent", "finance_agent", "general_agent", "hitl_approval", "synthesizer"]:
    queue = state.get("route_queue") or []
    completed = set(state.get("completed_agents") or [])
    for agent in queue:
        if agent not in completed:
            return f"{agent}_agent"  # type: ignore[return-value]
    if state.get("hitl_proposal") and not state.get("hitl_result"):
        return "hitl_approval"
    return "synthesizer"


# ---------------------------------------------------------------------------
# Graph Builder & Durable SqliteSaver Runtime
# ---------------------------------------------------------------------------

class AskCorpBrain:
    """Compiled LangGraph multi-agent workflow backed by durable SqliteSaver."""

    def __init__(self, checkpoint_path: str | None = None) -> None:
        cp_file = checkpoint_path or str(get_settings().checkpoint_file)
        if cp_file != ":memory:":
            get_settings().checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(cp_file, check_same_thread=False)
        self._checkpointer = SqliteSaver(self._conn)
        self._checkpointer.setup()
        self.graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(AskCorpState)
        builder.add_node("guardrail", guardrail_node)
        builder.add_node("supervisor", supervisor_node)
        builder.add_node("hr_agent", hr_agent_node)
        builder.add_node("it_agent", it_agent_node)
        builder.add_node("finance_agent", finance_agent_node)
        builder.add_node("general_agent", general_agent_node)
        builder.add_node("hitl_approval", hitl_approval_node)
        builder.add_node("synthesizer", synthesizer_node)

        builder.add_edge(START, "guardrail")
        builder.add_conditional_edges("guardrail", route_after_guardrail, {"supervisor": "supervisor", "__end__": END})

        dispatch_map = {
            "hr_agent": "hr_agent",
            "it_agent": "it_agent",
            "finance_agent": "finance_agent",
            "general_agent": "general_agent",
            "hitl_approval": "hitl_approval",
            "synthesizer": "synthesizer",
        }
        builder.add_conditional_edges("supervisor", route_next_agent, dispatch_map)
        builder.add_conditional_edges("hr_agent", route_next_agent, dispatch_map)
        builder.add_conditional_edges("it_agent", route_next_agent, dispatch_map)
        builder.add_conditional_edges("finance_agent", route_next_agent, dispatch_map)
        builder.add_conditional_edges("general_agent", route_next_agent, dispatch_map)

        builder.add_edge("hitl_approval", "synthesizer")
        builder.add_edge("synthesizer", END)

        return builder.compile(checkpointer=self._checkpointer)

    def run_chat(
        self,
        query: str,
        user: dict[str, Any],
        thread_id: str | None = None,
        provider: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        tid = thread_id or f"thr-{uuid.uuid4().hex[:10]}"
        settings = get_settings()
        prov = (provider or settings.default_llm_provider).strip().lower()
        mod = model or settings.default_model_for(prov)

        recorder = TraceRecorder(tid, user["email"], user["role"], query)
        cbs, meta, lf_enabled = get_langfuse_callback(user["email"], tid)
        recorder.langfuse_synced = lf_enabled

        config: dict[str, Any] = {"configurable": {"thread_id": tid}}
        if cbs:
            config["callbacks"] = cbs
        if meta:
            config["metadata"] = meta

        initial_state: AskCorpState = {
            "thread_id": tid,
            "user_query": query,
            "user_email": user["email"],
            "user_name": user["full_name"],
            "user_role": user["role"],
            "employee_id": user["employee_id"],
            "provider": prov,
            "model": mod,
            "spans": [],
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "estimated_cost_usd": 0.0,
        }

        out = self.graph.invoke(initial_state, config=config)
        interrupts = out.get("__interrupt__") or []

        # Populate telemetry trace
        for sp in out.get("spans") or []:
            recorder.add_span(sp["node"], sp["status"], sp["latency_ms"], sp.get("details"))
        recorder.guardrail_status = out.get("guardrail_status", "PASS")
        recorder.route_agents = out.get("route_queue") or []
        recorder.hitl_triggered = bool(interrupts)
        recorder.add_tokens(
            out.get("prompt_tokens", 0),
            out.get("completion_tokens", 0),
            out.get("actual_provider", prov),
            out.get("actual_model", mod),
            out.get("estimated_cost_usd", 0.0),
        )
        trace_info = recorder.save()

        # Deduplicate citations by citation string
        seen_cites: set[str] = set()
        unique_citations: list[dict[str, Any]] = []
        for c in out.get("citations") or []:
            tag = c.get("citation")
            if tag and tag not in seen_cites:
                seen_cites.add(tag)
                unique_citations.append(c)

        if interrupts:
            hitl_payload = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
            preview_answer = "\n\n".join((out.get("agent_outputs") or {}).values())
            return {
                "thread_id": tid,
                "status": "AWAITING_APPROVAL",
                "answer": preview_answer,
                "hitl_interrupt": hitl_payload,
                "guardrail": {
                    "status": out.get("guardrail_status", "PASS"),
                    "reason": out.get("guardrail_reason", ""),
                    "redacted_pii": out.get("redacted_pii") or [],
                },
                "routing": {
                    "agents": out.get("route_queue") or [],
                    "reasoning": out.get("supervisor_reasoning", ""),
                },
                "citations": unique_citations,
                "tool_calls": out.get("tool_calls") or [],
                "trace": trace_info,
            }

        return {
            "thread_id": tid,
            "status": "BLOCKED" if out.get("blocked") else "COMPLETED",
            "answer": out.get("final_answer", ""),
            "hitl_interrupt": None,
            "guardrail": {
                "status": out.get("guardrail_status", "PASS"),
                "reason": out.get("guardrail_reason", ""),
                "redacted_pii": out.get("redacted_pii") or [],
            },
            "routing": {
                "agents": out.get("route_queue") or [],
                "reasoning": out.get("supervisor_reasoning", ""),
            },
            "citations": unique_citations,
            "tool_calls": out.get("tool_calls") or [],
            "trace": trace_info,
        }

    def resume_hitl(
        self,
        thread_id: str,
        decision: Literal["approve", "reject"],
        approver: dict[str, Any],
        comment: str = "",
    ) -> dict[str, Any]:
        """Resume a paused LangGraph checkpoint using `Command(resume=...)`."""
        config: dict[str, Any] = {"configurable": {"thread_id": thread_id}}
        cbs, meta, _ = get_langfuse_callback(approver["email"], thread_id)
        if cbs:
            config["callbacks"] = cbs
        if meta:
            config["metadata"] = meta

        out = self.graph.invoke(
            Command(
                resume={
                    "decision": decision,
                    "decided_by": approver["email"],
                    "comment": comment,
                }
            ),
            config=config,
        )

        return {
            "thread_id": thread_id,
            "status": "COMPLETED",
            "answer": out.get("final_answer", ""),
            "hitl_result": out.get("hitl_result"),
            "tool_calls": out.get("tool_calls") or [],
            "spans": out.get("spans") or [],
        }


_brain_singleton: AskCorpBrain | None = None


def get_brain() -> AskCorpBrain:
    global _brain_singleton
    if _brain_singleton is None:
        _brain_singleton = AskCorpBrain()
    return _brain_singleton
