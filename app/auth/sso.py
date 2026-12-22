"""Enterprise SSO (Google OAuth2 / OIDC + Local SSO IdP Simulator), JWT & RBAC.

Supports TWO real authentication flows:
  1. Google OAuth 2.0 / OIDC Sign-In (`/api/auth/google/login` → `/api/auth/google/callback`)
     when GOOGLE_CLIENT_ID & GOOGLE_CLIENT_SECRET are set in `.env`.
  2. Enterprise SSO IdP Simulator (`/api/auth/sso/demo-login`) for instant, zero-friction
     testing of RBAC personas:
       - Employee (Murtuza Chawala) : Chat, RAG, IT tickets, request Expenses/Leaves
       - Manager  (Priya Deshmukh)  : All Employee permissions + Approve/Reject HITL requests
       - Admin    (Arjun Mehta)     : Full access + Admin Dashboard, KB Upload, Evals, Audit Logs
"""

from __future__ import annotations

import secrets
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.database import get_conn, log_audit, utc_now

bearer_scheme = HTTPBearer(auto_error=False)
COOKIE_NAME = "askcorp_jwt"

# In-memory CSRF state tokens for Google OAuth2 flow
_oauth_states: set[str] = set()


def create_access_token(user: dict[str, Any]) -> str:
    settings = get_settings()
    exp = datetime.now(timezone.utc) + timedelta(hours=settings.session_expire_hours)
    payload = {
        "sub": user["user_id"],
        "email": user["email"],
        "full_name": user["full_name"],
        "role": user["role"],
        "department": user["department"],
        "employee_id": user["employee_id"],
        "auth_provider": user.get("auth_provider", "enterprise_sso"),
        "avatar_initials": user.get("avatar_initials", "AC"),
        "exp": exp,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.jwt_secret_key, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired. Please sign in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token.") from exc


def get_sso_personas() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT user_id, email, full_name, role, department, employee_id, auth_provider, avatar_initials FROM users ORDER BY CASE role WHEN 'employee' THEN 1 WHEN 'manager' THEN 2 ELSE 3 END"
        ).fetchall()
        return [dict(r) for r in rows]


def authenticate_demo_sso(email: str) -> tuple[dict[str, Any], str]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE LOWER(email) = LOWER(?)", (email,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"SSO identity '{email}' not found.")
        user = dict(row)
    token = create_access_token(user)
    log_audit(user["email"], user["role"], "SSO_LOGIN", "enterprise_sso_idp", "SUCCESS", {"employee_id": user["employee_id"]})
    return user, token


def build_google_auth_url() -> str:
    settings = get_settings()
    if not settings.google_sso_enabled:
        raise HTTPException(
            status_code=400,
            detail="Google OAuth2 is not configured yet. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env, or use Enterprise SSO Demo Sign-In.",
        )
    state = secrets.token_urlsafe(24)
    _oauth_states.add(state)
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "online",
        "prompt": "select_account",
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)


async def exchange_google_code(code: str, state: str) -> tuple[dict[str, Any], str]:
    settings = get_settings()
    if state not in _oauth_states:
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state parameter.")
    _oauth_states.discard(state)

    async with httpx.AsyncClient(timeout=15) as client:
        token_resp = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if token_resp.status_code != 200:
            raise HTTPException(status_code=400, detail="Google OAuth token exchange failed.")
        access_token = token_resp.json().get("access_token")

        userinfo_resp = await client.get(
            "https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if userinfo_resp.status_code != 200:
            raise HTTPException(status_code=400, detail="Failed to retrieve Google OIDC user profile.")
        profile = userinfo_resp.json()

    email = profile["email"]
    full_name = profile.get("name") or email.split("@")[0]
    initials = "".join(part[0].upper() for part in full_name.split()[:2]) or "GO"
    user_id = f"usr-google-{profile.get('sub', secrets.token_hex(4))[:12]}"
    now = utc_now()

    # Upsert Google SSO user into local directory (mapped to EMP-101 demo employee profile)
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM users WHERE LOWER(email) = LOWER(?)", (email,)).fetchone()
        if existing:
            user = dict(existing)
        else:
            conn.execute(
                """INSERT INTO users
                   (user_id, email, full_name, role, department, employee_id, auth_provider, avatar_initials, created_at)
                   VALUES (?, ?, ?, 'admin', 'Enterprise SSO', 'EMP-101', 'google_oidc', ?, ?)""",
                (user_id, email, full_name, initials, now),
            )
            user = dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone())

    jwt_token = create_access_token(user)
    log_audit(user["email"], user["role"], "SSO_LOGIN", "google_oidc", "SUCCESS", {"provider": "google"})
    return user, jwt_token


def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    token = creds.credentials if creds else request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    payload = decode_access_token(token)
    return {
        "user_id": payload["sub"],
        "email": payload["email"],
        "full_name": payload["full_name"],
        "role": payload["role"],
        "department": payload["department"],
        "employee_id": payload["employee_id"],
        "auth_provider": payload.get("auth_provider", "enterprise_sso"),
        "avatar_initials": payload.get("avatar_initials", "AC"),
    }


def require_roles(*allowed_roles: str):
    def _checker(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        if user["role"] not in allowed_roles:
            log_audit(
                user["email"],
                user["role"],
                "RBAC_DENIED",
                f"requires:{','.join(allowed_roles)}",
                "DENIED",
                {},
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"RBAC Denied: Role '{user['role']}' does not have permission. Required: {', '.join(allowed_roles)}.",
            )
        return user

    return _checker
