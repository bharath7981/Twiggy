"""Phase 6 persistent conversation API, isolation, idempotency & Alembic 0002 tests."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from tests.conftest import chat_turn


def test_conversation_persistence_and_user_isolation(make_client):
    a = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    b = make_client({"diet": "nonveg", "allergens": [], "city": "Hyderabad", "budget": 1000})

    r1, _ = chat_turn(a, "Order dosa")
    conv_id = r1["conversation_id"]
    assert conv_id
    r2, _ = chat_turn(a, "Make it two")
    assert r2["conversation_id"] == conv_id

    convs = a.get("/api/conversations").raise_for_status().json()["conversations"]
    assert any(c["id"] == conv_id for c in convs)

    msgs = a.get(f"/api/conversations/{conv_id}/messages").raise_for_status().json()["messages"]
    assert len(msgs) >= 4
    # Sensitive reusable confirmation_id must NEVER be stored inside message metadata!
    blob = str(msgs)
    assert r1["confirmation_id"] not in blob
    assert r2["confirmation_id"] not in blob

    # User B cannot read, patch, or delete User A's conversation
    assert b.get(f"/api/conversations/{conv_id}").status_code == 404
    assert b.get(f"/api/conversations/{conv_id}/messages").status_code == 404
    assert b.patch(f"/api/conversations/{conv_id}", json={"title": "Hijack"}).status_code == 404
    assert b.delete(f"/api/conversations/{conv_id}").status_code == 404

    # Rename & archive
    upd = a.patch(f"/api/conversations/{conv_id}", json={"title": "Lunch chat"}).raise_for_status().json()
    assert upd["title"] == "Lunch chat"
    a.patch(f"/api/conversations/{conv_id}", json={"status": "ARCHIVED"}).raise_for_status()
    assert all(c["id"] != conv_id for c in a.get("/api/conversations").json()["conversations"])
    assert any(c["id"] == conv_id for c in a.get("/api/conversations?include_archived=true").json()["conversations"])


def test_client_request_id_prevents_duplicate_chat_mutation(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1 = c.post("/api/chat", json={"text": "Order dosa", "client_request_id": "req-abc-123"}).raise_for_status()
    assert "preview" in r1.text
    r2 = c.post("/api/chat", json={"text": "Order dosa", "client_request_id": "req-abc-123"}).raise_for_status()
    assert "already processed" in r2.text
    cart = c.post("/api/view_cart/invoke", json={}).json()
    assert sum(i["quantity"] for i in cart["items"]) == 1


def test_alembic_0002_upgrade_head_on_fresh_sqlite():
    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db_file = str(Path(tmp.name) / "mig0002.db")
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env["DB"] = db_file
    root = Path(__file__).resolve().parent.parent
    try:
        res = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=str(root), env=env, capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
        # Verify new tables exist
        import sqlite3
        with sqlite3.connect(db_file) as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"conversations", "conversation_messages", "agent_executions"}.issubset(tables)
        # Idempotent re-run
        res2 = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=str(root), env=env, capture_output=True, text=True)
        assert res2.returncode == 0, res2.stderr
    finally:
        tmp.cleanup()
