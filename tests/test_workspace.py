"""Run real LangGraph, FastMCP functions, SQLite, REST and streaming without cloud access."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.database import get_conn
from app.graph import workflow
from app.main import app
from app.rag.engine import get_rag_engine

EMPLOYEE = "murtuza.chawala@askcorp.io"
MANAGER = "priya.deshmukh@askcorp.io"
ADMIN = "arjun.mehta@askcorp.io"


def login(client, email):
    assert client.post("/api/auth/sso/demo-login", json={"email": email}).status_code == 200


@pytest.fixture
def client(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Local chat attempted a model or telemetry call")

    monkeypatch.setattr(workflow, "get_langfuse_callback", unexpected)
    monkeypatch.setattr(workflow, "invoke_with_fallback", unexpected)
    with TestClient(app) as client:
        login(client, EMPLOYEE)
        yield client


def chat(client, message, **options):
    response = client.post("/api/chat", json={"message": message, **options})
    assert response.status_code == 200, response.text
    return response.json()


def decide(client, tid, decision="approve"):
    return client.post("/api/hitl/decide", json={"thread_id": tid, "decision": decision})


def test_local_stream_private_checkpoint_and_trace(client):
    assert client.get("/api/models").json()["default_provider"] == "local"
    query = "Check my sick leave balance and VPN status. Email private@example.com."
    response = client.post("/api/chat/stream", json={"message": query})
    assert response.status_code == 200
    frames = [frame.splitlines() for frame in response.text.strip().split("\n\n")]
    spans = [json.loads(data[6:]) for event, data in frames if event == "event: span"]
    assert frames[-1][0] == "event: done"
    result = json.loads(frames[-2][1][6:])
    assert spans == result["trace"]["spans"]
    assert [s["node"] for s in spans] == ["guardrail", "supervisor", "hr_agent", "it_agent", "synthesizer"]
    assert "DEGRADED" in result["answer"] and "9" in result["answer"]
    assert result["trace"]["prompt_tokens"] == result["trace"]["completion_tokens"] == 0
    assert result["guardrail"]["status"] == "PII_REDACTED"
    with get_conn() as conn:
        assert "private@example.com" not in conn.execute("SELECT query FROM traces").fetchone()[0]
    config = {"configurable": {"thread_id": result["thread_id"]}}
    for snapshot in workflow.get_brain().graph.get_state_history(config):
        assert "private@example.com" not in str(snapshot.values)


@pytest.mark.parametrize(
    "message",
    [
        "Submit my client dinner expense",
        "Submit my ₹0 cab expense",
        "Submit ₹100 and ₹200 for dinner",
        "Submit my ₹12,3 flight expense",
        "Submit my ₹4.999 dinner expense",
        "Submit my ₹5k dinner expense",
        "Submit ₹4000 expense",
        "Submit leave request for 2 days",
        "Submit 0 days sick leave on 2099-10-12",
        "Submit leave starting 2099-02-30 for 2 days of casual leave",
    ],
)
def test_missing_or_ambiguous_inputs_do_not_create_approvals(client, message):
    result = chat(client, message)
    assert "request created" in result["answer"] and result["status"] == "COMPLETED"
    assert not client.get("/api/hitl/pending").json()["items"]


def test_question_and_negation_have_no_side_effects(client):
    for q in ["Do not raise a VPN ticket", "How do I open a P2 ticket?", "How do I submit ₹300 for a meal?"]:
        assert chat(client, q)["status"] == "COMPLETED"
    snapshot = client.get("/api/workspace/snapshot").json()
    assert [t["ticket_id"] for t in snapshot["it_tickets"]] == ["INC-1001"]
    assert client.get("/api/admin/observability").status_code == 403
    assert client.get("/api/admin/audit-logs").status_code == 403
    assert not get_rag_engine().search("leave", department="NoSuchDepartment")


def test_preview_role_and_restart_safe_approval(client):
    preview = client.get("/api/expenses/preview", params={"category": "Client Meals", "amount": 12500.75})
    assert preview.json()["approver_role_required"] == "admin"
    assert not client.get("/api/hitl/pending").json()["items"]
    result = chat(client, "Submit my ₹12,500.75 client dinner expense", thread_id="claim-001")
    assert result["hitl_interrupt"]["amount_inr"] == 12500.75
    assert client.post("/api/chat", json={"thread_id": "claim-001", "message": "VPN"}).status_code == 409
    workflow.get_brain().close()
    workflow._brain_singleton = None
    login(client, MANAGER)
    assert not client.get("/api/hitl/pending").json()["items"][0]["can_decide"]
    assert decide(client, "claim-001").status_code == 403
    login(client, ADMIN)
    assert decide(client, "claim-001").json()["hitl_result"]["decision"] == "APPROVED"
    assert decide(client, "claim-001").status_code == 404
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses WHERE amount_inr=12500.75").fetchone()[0] == 1


def test_self_review_and_rejection(client):
    login(client, MANAGER)
    tid = chat(client, "Submit ₹1,200 for team lunch")["thread_id"]
    assert decide(client, tid).status_code == 403
    login(client, EMPLOYEE)
    assert not client.get("/api/hitl/pending").json()["items"]
    login(client, ADMIN)
    assert decide(client, tid, "reject").json()["hitl_result"]["decision"] == "REJECTED"
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0] == 2


def test_failed_leave_write_rolls_back_and_can_be_rejected(client):
    tid = chat(client, "Submit 2 days of casual leave starting 2099-06-15")["thread_id"]
    with get_conn() as conn:
        conn.execute("UPDATE leave_balances SET casual_leave = 1 WHERE employee_id = 'EMP-101'")
    login(client, MANAGER)
    assert decide(client, tid).status_code == 409
    assert client.get("/api/hitl/pending").json()["items"][0]["status"] == "PENDING"
    with get_conn() as conn:
        assert not conn.execute("SELECT * FROM leave_requests").fetchall()
        assert not conn.execute("SELECT * FROM audit_logs WHERE action='HITL_APPROVED'").fetchall()
    assert decide(client, tid, "reject").json()["hitl_result"]["decision"] == "REJECTED"


def test_concurrent_review_commits_once(client):
    tid = chat(client, "Submit ₹4,500 client dinner expense")["thread_id"]
    login(client, MANAGER)
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: decide(client, tid).status_code, range(2)))
    assert sorted(statuses) in ([200, 409], [200, 404])
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses WHERE amount_inr=4500").fetchone()[0] == 1


@pytest.mark.parametrize(
    "category,amount,role",
    [
        ("Client Meals", 5000, "manager"),
        ("Team Offsite", 1200.01, "admin"),
        ("Home Office", 2500, "manager"),
        ("Travel", 10000.01, "admin"),
        ("Software / Learning", 10000, "manager"),
    ],
)
def test_preview_and_submission_agree(client, category, amount, role):
    preview = client.get("/api/expenses/preview", params={"category": category, "amount": amount})
    assert preview.status_code == 200
    assert preview.json()["approver_role_required"] == role
    request = chat(client, f"Submit my ₹{amount:.2f} {category} expense for approval.")
    assert request["status"] == "AWAITING_APPROVAL"
    for field in ("category", "amount_inr", "approver_role_required", "policy_flag"):
        assert request["hitl_interrupt"][field] == preview.json()[field]


def test_local_policy_answer_reads_documents_and_declines_unknowns(client):
    result = chat(client, "What is our hybrid WFH policy?")
    assert "3-2" in result["answer"]
    assert any(
        c["doc_id"] == "remote_work" and c["citation"] in result["answer"] for c in result["citations"]
    )
    assert "couldn't match" in chat(client, "quasar spectroscopy")["answer"]


def test_eval_endpoint_does_not_pollute_inbox(client):
    login(client, MANAGER)
    before = client.get("/api/hitl/pending").json()
    report = client.post("/api/evals/run").json()
    assert report["passed_cases"] == 15
    assert client.get("/api/hitl/pending").json() == before
    assert client.get("/api/admin/observability").json()["latest_eval"]["avg_groundedness"] is None


def test_explicit_model_evaluation_requires_a_connection(client):
    login(client, MANAGER)
    response = client.post("/api/evals/run?mode=configured")
    assert response.status_code == 400
    assert client.get("/api/admin/observability").json()["latest_eval"] is None
