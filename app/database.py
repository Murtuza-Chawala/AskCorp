"""SQLite enterprise database layer & realistic seed data for AskCorp.

Tables:
  - users           : SSO identities with RBAC roles (employee, manager, admin)
  - employees       : Employee directory linked to HR leave balances
  - leave_balances  : Annual/Sick/Paternity/Casual balances per employee
  - leave_requests  : Submitted leave requests (written only after HITL approval)
  - it_services     : Live enterprise service health status (VPN, SSO, Jira, etc.)
  - it_tickets      : IT support tickets (P1-P4)
  - expenses        : Expense claims (written only after HITL approval)
  - pending_hitl    : Active LangGraph interrupt() approvals waiting for Manager/Admin
  - audit_logs      : Immutable security & RBAC audit log
  - traces          : Built-in Langfuse-compatible execution traces & node spans
  - eval_runs       : Historical LLM-as-a-Judge evaluation suite runs
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import get_settings


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_db_override: ContextVar[Path | None] = ContextVar("db_override", default=None)


@contextmanager
def isolated_database(path: Path) -> Iterator[None]:
    """Scope tool calls and traces to an evaluation, including LangGraph worker contexts."""
    token = _db_override.set(path)
    try:
        yield
    finally:
        _db_override.reset(token)


def get_db_path() -> Path:
    path = _db_override.get() or get_settings().db_file
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS chat_runs (thread_id TEXT PRIMARY KEY);

CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('employee', 'manager', 'admin')),
    department TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    auth_provider TEXT NOT NULL DEFAULT 'enterprise_sso',
    avatar_initials TEXT NOT NULL DEFAULT 'AC',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS employees (
    employee_id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    department TEXT NOT NULL,
    title TEXT NOT NULL,
    manager_id TEXT,
    location TEXT NOT NULL,
    joining_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leave_balances (
    employee_id TEXT PRIMARY KEY,
    privilege_leave INTEGER NOT NULL DEFAULT 14,
    sick_leave INTEGER NOT NULL DEFAULT 9,
    paternity_leave INTEGER NOT NULL DEFAULT 15,
    casual_leave INTEGER NOT NULL DEFAULT 4,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(employee_id) REFERENCES employees(employee_id)
);

CREATE TABLE IF NOT EXISTS leave_requests (
    request_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    leave_type TEXT NOT NULL,
    days INTEGER NOT NULL,
    start_date TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'APPROVED',
    approved_by TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(employee_id) REFERENCES employees(employee_id)
);

CREATE TABLE IF NOT EXISTS it_services (
    service_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('OPERATIONAL', 'DEGRADED', 'OUTAGE')),
    region TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    incident_note TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS it_tickets (
    ticket_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    priority TEXT NOT NULL CHECK(priority IN ('P1', 'P2', 'P3', 'P4')),
    category TEXT NOT NULL,
    summary TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    assigned_team TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expenses (
    expense_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    category TEXT NOT NULL,
    amount_inr REAL NOT NULL,
    description TEXT NOT NULL,
    receipt_ref TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'APPROVED',
    policy_flag TEXT NOT NULL DEFAULT 'WITHIN_POLICY',
    approved_by TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pending_hitl (
    hitl_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    requested_by_name TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING', 'APPROVED', 'REJECTED')),
    decided_by TEXT,
    decision_comment TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    actor_email TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    resource TEXT NOT NULL,
    status TEXT NOT NULL,
    details_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS traces (
    trace_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    user_email TEXT NOT NULL,
    user_role TEXT NOT NULL,
    query TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    route_agents TEXT NOT NULL,
    guardrail_status TEXT NOT NULL,
    hitl_triggered INTEGER NOT NULL DEFAULT 0,
    total_latency_ms INTEGER NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    spans_json TEXT NOT NULL,
    langfuse_synced INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS eval_runs (
    run_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    total_cases INTEGER NOT NULL,
    passed_cases INTEGER NOT NULL,
    pass_rate REAL NOT NULL,
    routing_accuracy REAL NOT NULL,
    avg_groundedness REAL NOT NULL,
    guardrail_accuracy REAL NOT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def init_db(db_path: Path | None = None) -> None:
    """Create schema and seed realistic demo data idempotently."""
    now = utc_now()
    with get_conn(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute("INSERT OR IGNORE INTO chat_runs SELECT thread_id FROM traces UNION SELECT thread_id FROM pending_hitl")

        # Seed employees
        employees = [
            ("EMP-101", "Murtuza Chawala", "murtuza.chawala@askcorp.io", "AI CoE", "AI Tech Lead", "EMP-201", "Pune, India", "2021-07-12"),
            ("EMP-201", "Priya Deshmukh", "priya.deshmukh@askcorp.io", "Engineering", "Engineering Manager", "EMP-301", "Bengaluru, India", "2019-03-04"),
            ("EMP-301", "Arjun Mehta", "arjun.mehta@askcorp.io", "IT & Security", "VP Platform & Admin", None, "Mumbai, India", "2017-08-21"),
            ("EMP-102", "Sneha Kulkarni", "sneha.kulkarni@askcorp.io", "Product", "Senior Product Manager", "EMP-201", "Pune, India", "2022-05-09"),
        ]
        conn.executemany(
            """INSERT OR IGNORE INTO employees
               (employee_id, full_name, email, department, title, manager_id, location, joining_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            employees,
        )

        # Seed SSO users (Employee, Manager, Admin personas)
        users = [
            ("usr-emp-101", "murtuza.chawala@askcorp.io", "Murtuza Chawala", "employee", "AI CoE", "EMP-101", "enterprise_sso", "MC", now),
            ("usr-mgr-201", "priya.deshmukh@askcorp.io", "Priya Deshmukh", "manager", "Engineering", "EMP-201", "enterprise_sso", "PD", now),
            ("usr-adm-301", "arjun.mehta@askcorp.io", "Arjun Mehta", "admin", "IT & Security", "EMP-301", "enterprise_sso", "AM", now),
        ]
        conn.executemany(
            """INSERT OR IGNORE INTO users
               (user_id, email, full_name, role, department, employee_id, auth_provider, avatar_initials, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            users,
        )

        # Seed leave balances
        balances = [
            ("EMP-101", 14, 9, 15, 4, now),
            ("EMP-201", 18, 11, 0, 5, now),
            ("EMP-301", 16, 10, 15, 6, now),
            ("EMP-102", 12, 8, 0, 3, now),
        ]
        conn.executemany(
            """INSERT OR IGNORE INTO leave_balances
               (employee_id, privilege_leave, sick_leave, paternity_leave, casual_leave, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            balances,
        )

        # Seed IT services (notice Corporate VPN is DEGRADED for realistic troubleshooting demos!)
        services = [
            ("SVC-VPN", "Corporate VPN Gateway (ap-south1)", "DEGRADED", "ap-south-1", 410, "Elevated packet loss on primary tunnel; switch to vpn-eu-west1 or log a P2 ticket.", now),
            ("SVC-SSO", "Enterprise SSO / Okta OIDC", "OPERATIONAL", "global", 42, "All identity providers healthy.", now),
            ("SVC-MAIL", "Microsoft 365 & Teams", "OPERATIONAL", "global", 65, "No active incidents.", now),
            ("SVC-JIRA", "Jira & Confluence Cloud", "OPERATIONAL", "eu-west-1", 98, "Nominal performance.", now),
            ("SVC-GIT", "GitLab Enterprise & CI Runners", "OPERATIONAL", "ap-south-1", 55, "All build runners online.", now),
        ]
        conn.executemany(
            """INSERT OR IGNORE INTO it_services
               (service_id, name, status, region, latency_ms, incident_note, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            services,
        )

        # Seed initial IT tickets
        tickets = [
            ("INC-1001", "EMP-101", "P3", "Software Access", "Renew JetBrains & Cursor Enterprise license", "Annual IDE license renewal requested.", "RESOLVED", "Workplace IT", now),
            ("INC-1002", "EMP-102", "P2", "Network / VPN", "Intermittent VPN disconnect on Pune hub", "WireGuard session drops every 15 mins.", "IN_PROGRESS", "NetOps L2", now),
        ]
        conn.executemany(
            """INSERT OR IGNORE INTO it_tickets
               (ticket_id, employee_id, priority, category, summary, description, status, assigned_team, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            tickets,
        )

        # Seed initial approved expenses
        expenses = [
            ("EXP-5001", "EMP-101", "Software / Learning", 8500.0, "AWS Machine Learning Specialty Exam Voucher", "INV-AWS-2026-881", "APPROVED", "WITHIN_POLICY", "priya.deshmukh@askcorp.io", now),
            ("EXP-5002", "EMP-101", "Client Meals", 3200.0, "Architecture review lunch with Vodafone stakeholders", "RCPT-2026-114", "APPROVED", "WITHIN_POLICY", "priya.deshmukh@askcorp.io", now),
        ]
        conn.executemany(
            """INSERT OR IGNORE INTO expenses
               (expense_id, employee_id, category, amount_inr, description, receipt_ref, status, policy_flag, approved_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            expenses,
        )


def log_audit(
    actor_email: str,
    actor_role: str,
    action: str,
    resource: str,
    status: str = "SUCCESS",
    details: dict[str, Any] | None = None,
    db_path: Path | None = None,
    *, conn: sqlite3.Connection | None = None,
) -> None:
    with (nullcontext(conn) if conn is not None else get_conn(db_path)) as conn:
        conn.execute(
            """INSERT INTO audit_logs
               (timestamp, actor_email, actor_role, action, resource, status, details_json)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (utc_now(), actor_email, actor_role, action, resource, status, json.dumps(details or {})),
        )
