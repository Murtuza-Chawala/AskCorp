"""AskCorp FastMCP Enterprise Tool Server.

Exposes clean, least-privilege MCP tools backed by SQLite across 3 enterprise domains:
  - HR      : get_leave_balance, submit_leave_request, list_leave_requests
  - IT      : get_it_service_status, list_it_tickets, create_it_ticket
  - Finance : list_expenses, validate_expense_policy, record_approved_expense

Can run standalone over stdio/SSE (`python -m mcp_server.server`) for external MCP
clients (Claude Desktop, Cursor, Inspector) AND is directly invocable in-process by
AskCorp's LangGraph specialist agents so the single-container demo needs zero extra ports.
"""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import nullcontext
from typing import Any

from fastmcp import FastMCP

from app.database import get_conn, init_db, utc_now

mcp = FastMCP(
    name="AskCorp Enterprise Tools",
    instructions="Enterprise HR, IT Service Desk, and Finance tools backed by SQLite.",
)


# ---------------------------------------------------------------------------
# HR TOOLS
# ---------------------------------------------------------------------------

def _get_leave_balance(employee_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            """SELECT e.employee_id, e.full_name, e.department, e.title,
                      l.privilege_leave, l.sick_leave, l.paternity_leave, l.casual_leave, l.updated_at
               FROM employees e
               JOIN leave_balances l ON e.employee_id = l.employee_id
               WHERE e.employee_id = ?""",
            (employee_id,),
        ).fetchone()
        if not row:
            return {"found": False, "error": f"Employee {employee_id} not found."}
        return {"found": True, **dict(row)}


@mcp.tool()
def get_leave_balance(employee_id: str = "EMP-101") -> dict[str, Any]:
    """Read-only: Return an employee's current HR leave balances (PL, SL, Paternity, Casual)."""
    return _get_leave_balance(employee_id)


def _list_leave_requests(employee_id: str) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM leave_requests WHERE employee_id = ? ORDER BY created_at DESC LIMIT 10",
            (employee_id,),
        ).fetchall()
        return [dict(r) for r in rows]


@mcp.tool()
def list_leave_requests(employee_id: str = "EMP-101") -> list[dict[str, Any]]:
    """Read-only: List recent leave requests submitted by an employee."""
    return _list_leave_requests(employee_id)


def _submit_leave_request(
    employee_id: str,
    leave_type: str,
    days: int,
    start_date: str,
    reason: str,
    approved_by: str,
    *, conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Write tool — invoked ONLY after Manager/Admin HITL approval."""
    col_map = {
        "privilege": "privilege_leave",
        "pl": "privilege_leave",
        "annual": "privilege_leave",
        "sick": "sick_leave",
        "sl": "sick_leave",
        "paternity": "paternity_leave",
        "casual": "casual_leave",
        "cl": "casual_leave",
    }
    col = col_map.get(leave_type.lower().strip())
    if not col or days <= 0:
        return {"ok": False, "error": "Invalid leave type or duration."}
    req_id = f"LV-{uuid.uuid4().hex[:6].upper()}"
    now = utc_now()
    with (nullcontext(conn) if conn is not None else get_conn()) as conn:
        bal = conn.execute(
            f"SELECT {col} FROM leave_balances WHERE employee_id = ?", (employee_id,)
        ).fetchone()
        if not bal:
            return {"ok": False, "error": f"Employee {employee_id} not found."}
        current = int(bal[0])
        if days > current:
            return {
                "ok": False,
                "error": f"Insufficient {col.replace('_', ' ')} balance ({current} available, {days} requested).",
            }
        conn.execute(
            f"UPDATE leave_balances SET {col} = ?, updated_at = ? WHERE employee_id = ?",
            (current - days, now, employee_id),
        )
        conn.execute(
            """INSERT INTO leave_requests
               (request_id, employee_id, leave_type, days, start_date, reason, status, approved_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 'APPROVED', ?, ?)""",
            (req_id, employee_id, leave_type, days, start_date, reason, approved_by, now),
        )
    return {
        "ok": True,
        "request_id": req_id,
        "employee_id": employee_id,
        "leave_type": leave_type,
        "days": days,
        "remaining_balance": current - days,
        "approved_by": approved_by,
        "status": "APPROVED",
    }


@mcp.tool()
def submit_leave_request(
    employee_id: str,
    leave_type: str,
    days: int,
    start_date: str,
    reason: str,
    approved_by: str,
) -> dict[str, Any]:
    """Write: Commit an approved leave request to HR DB and deduct balance (post-HITL only)."""
    return _submit_leave_request(employee_id, leave_type, days, start_date, reason, approved_by)


# ---------------------------------------------------------------------------
# IT SERVICE DESK TOOLS
# ---------------------------------------------------------------------------

def _get_it_service_status(service_query: str = "") -> list[dict[str, Any]]:
    with get_conn() as conn:
        if service_query.strip():
            like = f"%{service_query.strip()}%"
            rows = conn.execute(
                "SELECT * FROM it_services WHERE LOWER(name) LIKE LOWER(?) OR LOWER(service_id) LIKE LOWER(?)",
                (like, like),
            ).fetchall()
            if rows:
                return [dict(r) for r in rows]
        rows = conn.execute("SELECT * FROM it_services ORDER BY service_id").fetchall()
        return [dict(r) for r in rows]


@mcp.tool()
def get_it_service_status(service_query: str = "") -> list[dict[str, Any]]:
    """Read-only: Check live health status of corporate IT services (VPN, SSO, Mail, Jira, GitLab)."""
    return _get_it_service_status(service_query)


def _list_it_tickets(employee_id: str = "") -> list[dict[str, Any]]:
    with get_conn() as conn:
        if employee_id.strip():
            rows = conn.execute(
                "SELECT * FROM it_tickets WHERE employee_id = ? ORDER BY created_at DESC LIMIT 15",
                (employee_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM it_tickets ORDER BY created_at DESC LIMIT 15"
            ).fetchall()
        return [dict(r) for r in rows]


@mcp.tool()
def list_it_tickets(employee_id: str = "") -> list[dict[str, Any]]:
    """Read-only: List existing IT Service Desk tickets."""
    return _list_it_tickets(employee_id)


def _create_it_ticket(
    employee_id: str,
    priority: str,
    category: str,
    summary: str,
    description: str,
) -> dict[str, Any]:
    prio = priority.upper().strip()
    if prio not in ("P1", "P2", "P3", "P4"):
        prio = "P3"
    team = "NetOps L2" if "vpn" in (category + summary).lower() else "Workplace IT"
    if prio == "P1":
        team = "Major Incident Command"
    ticket_id = f"INC-{uuid.uuid4().hex[:5].upper()}"
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO it_tickets
               (ticket_id, employee_id, priority, category, summary, description, status, assigned_team, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)""",
            (ticket_id, employee_id, prio, category, summary, description, team, now),
        )
    return {
        "ok": True,
        "ticket_id": ticket_id,
        "priority": prio,
        "category": category,
        "summary": summary,
        "assigned_team": team,
        "status": "OPEN",
        "created_at": now,
    }


@mcp.tool()
def create_it_ticket(
    employee_id: str,
    priority: str,
    category: str,
    summary: str,
    description: str,
) -> dict[str, Any]:
    """Write: Create a new IT incident ticket (P1-P4) in the IT Service Desk database."""
    return _create_it_ticket(employee_id, priority, category, summary, description)


# ---------------------------------------------------------------------------
# FINANCE EXPENSE TOOLS
# ---------------------------------------------------------------------------

def _list_expenses(employee_id: str = "") -> list[dict[str, Any]]:
    with get_conn() as conn:
        if employee_id.strip():
            rows = conn.execute(
                "SELECT * FROM expenses WHERE employee_id = ? ORDER BY created_at DESC LIMIT 15",
                (employee_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM expenses ORDER BY created_at DESC LIMIT 15"
            ).fetchall()
        return [dict(r) for r in rows]


@mcp.tool()
def list_expenses(employee_id: str = "") -> list[dict[str, Any]]:
    """Read-only: List recorded employee expense claims."""
    return _list_expenses(employee_id)


def _validate_expense_policy(category: str, amount_inr: float) -> dict[str, Any]:
    """Dry-run policy validator before triggering Finance HITL approval."""
    limits = {
        "client meals": 5000.0,
        "team offsite": 1200.0,
        "travel": 25000.0,
        "software / learning": 15000.0,
        "home office": 25000.0,
    }
    key = category.lower().strip()
    matched_limit = 5000.0
    for k, v in limits.items():
        if k in key or any(word in key for word in k.split()):
            matched_limit = v
            break

    flags: list[str] = []
    if amount_inr > matched_limit:
        flags.append(f"EXCEEDS_STANDARD_LIMIT (₹{amount_inr:,.0f} > ₹{matched_limit:,.0f})")
    if amount_inr > 10000.0:
        flags.append("HIGH_VALUE_REQUIRES_FINANCE_REVIEW")
    policy_flag = " | ".join(flags) if flags else "WITHIN_POLICY"

    return {
        "category": category,
        "amount_inr": round(float(amount_inr), 2),
        "standard_limit_inr": matched_limit,
        "policy_flag": policy_flag,
        "requires_hitl": True,
        "approver_role_required": "admin" if amount_inr > 10000 or amount_inr > matched_limit else "manager",
    }


@mcp.tool()
def validate_expense_policy(category: str, amount_inr: float) -> dict[str, Any]:
    """Read-only dry-run: Check an expense claim against corporate reimbursement policy limits."""
    return _validate_expense_policy(category, amount_inr)


def _record_approved_expense(
    employee_id: str,
    category: str,
    amount_inr: float,
    description: str,
    receipt_ref: str,
    policy_flag: str,
    approved_by: str,
    *, conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Write tool — invoked ONLY after Manager/Admin HITL approval."""
    expense_id = f"EXP-{uuid.uuid4().hex[:5].upper()}"
    now = utc_now()
    with (nullcontext(conn) if conn is not None else get_conn()) as conn:
        conn.execute(
            """INSERT INTO expenses
               (expense_id, employee_id, category, amount_inr, description, receipt_ref, status, policy_flag, approved_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 'APPROVED', ?, ?, ?)""",
            (expense_id, employee_id, category, float(amount_inr), description, receipt_ref, policy_flag, approved_by, now),
        )
    return {
        "ok": True,
        "expense_id": expense_id,
        "employee_id": employee_id,
        "category": category,
        "amount_inr": float(amount_inr),
        "policy_flag": policy_flag,
        "status": "APPROVED",
        "approved_by": approved_by,
        "created_at": now,
    }


@mcp.tool()
def record_approved_expense(
    employee_id: str,
    category: str,
    amount_inr: float,
    description: str,
    receipt_ref: str,
    policy_flag: str,
    approved_by: str,
) -> dict[str, Any]:
    """Write: Commit a manager-approved expense claim to the Finance SQLite ledger (post-HITL only)."""
    return _record_approved_expense(
        employee_id, category, amount_inr, description, receipt_ref, policy_flag, approved_by
    )


def get_mcp_tool_catalog() -> list[dict[str, str]]:
    """Return metadata about all registered FastMCP tools for the Admin & Learn dashboard."""
    return [
        {"name": "get_leave_balance", "domain": "HR", "access": "READ", "description": "Fetch employee PL/SL/Paternity/Casual balances"},
        {"name": "list_leave_requests", "domain": "HR", "access": "READ", "description": "List submitted leave requests for an employee"},
        {"name": "submit_leave_request", "domain": "HR", "access": "WRITE (HITL)", "description": "Commit approved leave request & deduct balance"},
        {"name": "get_it_service_status", "domain": "IT", "access": "READ", "description": "Check live health of VPN, SSO, Mail, Jira, GitLab"},
        {"name": "list_it_tickets", "domain": "IT", "access": "READ", "description": "List IT Service Desk incident tickets"},
        {"name": "create_it_ticket", "domain": "IT", "access": "WRITE", "description": "Raise a P1-P4 IT support ticket in SQLite"},
        {"name": "list_expenses", "domain": "Finance", "access": "READ", "description": "List employee expense claims in Finance ledger"},
        {"name": "validate_expense_policy", "domain": "Finance", "access": "READ (Dry-Run)", "description": "Validate expense limits & flags before HITL"},
        {"name": "record_approved_expense", "domain": "Finance", "access": "WRITE (HITL)", "description": "Commit manager-approved expense claim to ledger"},
    ]


if __name__ == "__main__":
    init_db()
    mcp.run()
