"""Phase 8 collaborative group membership, permissions, SSE auth, spending limits, and Alembic 0003 tests."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx


def test_group_membership_same_names_subtotals_and_permissions(server_url: str, make_client):
    host = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    g = host.post("/api/group", json={"restaurant_id": "R001", "title": "Office Lunch", "spending_limit": 1000}).raise_for_status().json()
    gid = g["id"]

    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as c1, \
        httpx.Client(base_url=server_url, trust_env=False, timeout=15) as c2:
        # Two guests with IDENTICAL display names stay independent participants
        j1 = c1.post(f"/api/group/{gid}/join", json={"display_name": "Sam", "diet": "veg", "allergens": []}).raise_for_status().json()
        j2 = c2.post(f"/api/group/{gid}/join", json={"display_name": "Sam", "diet": "veg", "allergens": []}).raise_for_status().json()
        assert j1["participant"]["id"] != j2["participant"]["id"]
        t1, t2 = j1["participant_token"], j2["participant_token"]

        # Sam #1 adds 1x D0001 (₹343)
        a1 = c1.post(
            f"/api/group/{gid}/items",
            headers={"X-Participant-Token": t1},
            json={"participant_name": "Sam", "dish_id": "D0001", "quantity": 1, "diet": "veg", "allergens": []},
        ).raise_for_status().json()
        item1_id = a1["items"][0]["id"]

        # Spending limit blocks adding 2x D0001 (343 + 686 = 1029 > 1000)
        over = c2.post(
            f"/api/group/{gid}/items",
            headers={"X-Participant-Token": t2},
            json={"participant_name": "Sam", "dish_id": "D0001", "quantity": 2, "diet": "veg", "allergens": []},
        )
        assert over.status_code == 400 and "limit" in over.text.lower()

        # Sam #2 adds 1x D0001 (total = 686 <= 1000)
        a2 = c2.post(
            f"/api/group/{gid}/items",
            headers={"X-Participant-Token": t2},
            json={"participant_name": "Sam", "dish_id": "D0001", "quantity": 1, "diet": "veg", "allergens": []},
        ).raise_for_status().json()
        assert a2["total"] == 686
        assert len(a2["participant_subtotals"]) == 2
        assert all(s["subtotal"] == 343 for s in a2["participant_subtotals"])

        # Sam #2 cannot PATCH or DELETE Sam #1's item
        assert c2.patch(f"/api/group/{gid}/items/{item1_id}", headers={"X-Participant-Token": t2}, json={"quantity": 2}).status_code == 403
        assert c2.delete(f"/api/group/{gid}/items/{item1_id}", headers={"X-Participant-Token": t2}).status_code == 403

        # Sam #1 marks ready & updates own item quantity
        assert c1.post(f"/api/group/{gid}/ready", headers={"X-Participant-Token": t1}, json={"ready": True}).status_code == 200
        upd = c1.patch(f"/api/group/{gid}/items/{item1_id}", headers={"X-Participant-Token": t1}, json={"quantity": 1}).raise_for_status().json()
        assert upd["total"] == 686

        # Host locks group -> participant edits rejected
        assert host.post(f"/api/group/{gid}/lock").raise_for_status().json()["status"] == "LOCKED"
        assert c1.post(
            f"/api/group/{gid}/items",
            headers={"X-Participant-Token": t1},
            json={"participant_name": "Sam", "dish_id": "D0001", "quantity": 1, "diet": "veg", "allergens": []},
        ).status_code == 400
        assert host.post(f"/api/group/{gid}/reopen").raise_for_status().json()["status"] == "OPEN"

        # Host revokes invitation -> new guests cannot join
        host.post(f"/api/group/{gid}/revoke-invite").raise_for_status()
        assert c1.post(f"/api/group/{gid}/join", json={"display_name": "Late", "diet": "veg", "allergens": []}).status_code == 400

        # Unauthorized SSE stream rejected
        assert c1.get(f"/api/group/{gid}/events").status_code == 401

        # Host deactivates Sam #2 -> loses mutation permission
        host.delete(f"/api/group/{gid}/participants/{j2['participant']['id']}").raise_for_status()
        assert c2.post(f"/api/group/{gid}/ready", headers={"X-Participant-Token": t2}, json={"ready": True}).status_code == 403

        # Host loads group into cart & previews
        loaded = host.post(f"/api/group/{gid}/checkout").raise_for_status().json()
        assert loaded["total"] == 686


def test_alembic_0003_upgrade_head_on_fresh_sqlite():
    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db_file = str(Path(tmp.name) / "mig0003.db")
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env["DB"] = db_file
    root = Path(__file__).resolve().parent.parent
    try:
        r1 = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=str(root), env=env, capture_output=True, text=True)
        assert r1.returncode == 0, r1.stderr
        with sqlite3.connect(db_file) as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"group_participants", "group_events", "user_favourites"}.issubset(tables)
        r2 = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=str(root), env=env, capture_output=True, text=True)
        assert r2.returncode == 0, r2.stderr
    finally:
        tmp.cleanup()
