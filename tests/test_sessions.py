"""Session lifecycle, revocation, expiry & inactive-user tests (Phase 2)."""

from __future__ import annotations

import secrets
import time

import httpx
from sqlalchemy import update


def test_independent_sessions_and_selective_logout(server_url: str):
    email = f"{secrets.token_hex(6)}@example.org"
    pw = "StrongPass123!"
    profile = {"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500}
    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as c:
        t1 = c.post("/api/signup", json={"email": email, "password": pw, "profile": profile}).raise_for_status().json()["token"]
        t2 = c.post("/api/login", json={"email": email, "password": pw}).raise_for_status().json()["token"]
        assert t1 != t2

        # Logout session 1 only; session 2 must stay active
        c.post("/api/logout", headers={"Authorization": f"Bearer {t1}"}).raise_for_status()
        assert c.get("/api/profile", headers={"Authorization": f"Bearer {t1}"}).status_code == 401
        assert c.get("/api/profile", headers={"Authorization": f"Bearer {t2}"}).status_code == 200


def test_expired_revoked_and_inactive_user_rejected_in_db(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    db_file = str(tmp_path / "sessions.db")
    code = """
import time
from sqlalchemy import select
import db, commerce
p = commerce.Profile(city="Bengaluru", diet="veg", allergens=[], budget=500)
tok_exp = commerce.create(p)["token"]
assert commerce.verify_session_token(tok_exp) is not None
with db.write_session() as s:
    row = s.get(db.SessionRow, commerce.digest(tok_exp))
    row.expires_at = time.time() - 5
assert commerce.verify_session_token(tok_exp) is None

# Soft revocation records revoked_at timestamp
tok_rev = commerce.create(p)["token"]
commerce.revoke_session_token(tok_rev)
assert commerce.verify_session_token(tok_rev) is None
with db.read_session() as s:
    row = s.get(db.SessionRow, commerce.digest(tok_rev))
    assert row is not None and row.revoked_at is not None

# Inactive user cannot verify token or issue new session
tok_inact = commerce.create(p)["token"]
u_id = commerce.verify_session_token(tok_inact)
with db.write_session() as s:
    u = s.get(db.UserRow, u_id)
    u.is_active = False
assert commerce.verify_session_token(tok_inact) is None
try:
    commerce.issue_for_user(u_id)
    raise AssertionError("Should reject inactive user")
except ValueError:
    pass
print("SESSION_CHECKS_OK")
db.engine.dispose()
"""
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env["DB"] = db_file
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(root), env=env, capture_output=True, text=True, check=True)
    assert proc.stdout.strip().splitlines()[-1] == "SESSION_CHECKS_OK"
