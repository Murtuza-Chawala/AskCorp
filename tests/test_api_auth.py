"""FastAPI endpoint, SSO JWT Authentication, and RBAC enforcement tests."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_and_sso_config():
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "healthy"

        cfg = client.get("/api/auth/config")
        assert cfg.status_code == 200
        roles = {p["role"] for p in cfg.json()["personas"]}
        assert roles == {"employee", "manager", "admin"}


def test_rbac_blocks_employee_from_hitl_approval_and_allows_manager():
    with TestClient(app) as client:
        # Unauthenticated request rejected
        assert client.get("/api/auth/me").status_code == 401

        # Sign in as Employee (Murtuza)
        emp_login = client.post("/api/auth/sso/demo-login", json={"email": "murtuza.chawala@askcorp.io"})
        assert emp_login.status_code == 200
        emp_token = emp_login.json()["access_token"]

        # Employee CANNOT call manager-only HITL decide endpoint -> 403 RBAC Denied!
        denied = client.post(
            "/api/hitl/decide",
            json={"thread_id": "nonexistent", "decision": "approve"},
            headers={"Authorization": f"Bearer {emp_token}"},
        )
        assert denied.status_code == 403
        assert "RBAC Denied" in denied.json()["detail"]

        # Sign in as Manager (Priya) -> passes RBAC check (404 because thread doesn't exist, NOT 403!)
        mgr_login = client.post("/api/auth/sso/demo-login", json={"email": "priya.deshmukh@askcorp.io"})
        assert mgr_login.status_code == 200
        mgr_token = mgr_login.json()["access_token"]

        allowed = client.post(
            "/api/hitl/decide",
            json={"thread_id": "nonexistent", "decision": "approve"},
            headers={"Authorization": f"Bearer {mgr_token}"},
        )
        assert allowed.status_code == 404
