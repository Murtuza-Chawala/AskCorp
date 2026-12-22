"""Tests for FastMCP SQLite enterprise tools."""

from app.database import init_db
from mcp_server.server import (
    _create_it_ticket,
    _get_it_service_status,
    _get_leave_balance,
    _record_approved_expense,
    _validate_expense_policy,
    get_mcp_tool_catalog,
)


def test_hr_leave_balance_read():
    init_db()
    bal = _get_leave_balance("EMP-101")
    assert bal["found"] is True
    assert bal["full_name"] == "Murtuza Chawala"
    assert bal["paternity_leave"] >= 0


def test_it_service_status_and_ticket_creation():
    init_db()
    svcs = _get_it_service_status("vpn")
    assert len(svcs) >= 1
    assert svcs[0]["status"] == "DEGRADED"

    ticket = _create_it_ticket("EMP-101", "P2", "Network / VPN", "Pytest VPN check", "Automated test ticket")
    assert ticket["ok"] is True
    assert ticket["ticket_id"].startswith("INC-")
    assert ticket["priority"] == "P2"


def test_finance_policy_validation_and_expense_commit():
    init_db()
    v1 = _validate_expense_policy("Client Meals", 4500.0)
    assert v1["policy_flag"] == "WITHIN_POLICY"
    assert v1["approver_role_required"] == "manager"

    v2 = _validate_expense_policy("Client Meals", 12500.0)
    assert "HIGH_VALUE" in v2["policy_flag"]
    assert v2["approver_role_required"] == "admin"

    rec = _record_approved_expense("EMP-101", "Client Meals", 4500.0, "Pytest dinner", "RCPT-TEST", "WITHIN_POLICY", "priya.deshmukh@askcorp.io")
    assert rec["ok"] is True
    assert rec["expense_id"].startswith("EXP-")
    assert len(get_mcp_tool_catalog()) == 9
