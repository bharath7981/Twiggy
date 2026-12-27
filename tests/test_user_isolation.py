"""Comprehensive cross-user isolation tests (Phase 2)."""

from __future__ import annotations

import json

from tests.conftest import chat_turn


def test_full_user_isolation_across_all_resources(make_client):
    a = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000, "address": "User A Secret St"})
    b = make_client({"diet": "nonveg", "allergens": ["peanut"], "city": "Hyderabad", "budget": 300, "address": "User B Home"})

    # Profile isolation
    assert a.get("/api/profile").json()["city"] == "Bengaluru"
    assert b.get("/api/profile").json()["city"] == "Hyderabad"

    # Cart & planner state isolation
    r_a, _ = chat_turn(a, "spicy paneer under 500")
    assert r_a["kind"] == "preview"
    assert b.post("/api/view_cart/invoke", json={}).json()["items"] == []

    # Confirmation isolation
    key_a = r_a["confirmation_id"]
    assert b.post("/api/place_order/invoke", json={"confirmation_id": key_a}).status_code == 400
    assert a.post("/api/place_order/invoke", json={"confirmation_id": key_a}).status_code == 200

    # Order history, tracking, cancel & address isolation
    orders_a = a.get("/api/orders").json()["orders"]
    assert len(orders_a) == 1
    oid_a = orders_a[0]["order_id"]
    assert b.get("/api/orders").json()["orders"] == []
    assert b.post("/api/track_order/invoke", json={"order_id": oid_a}).status_code == 400
    assert b.post("/api/cancel_order/invoke", json={"order_id": oid_a}).status_code == 400

    # Preference summary isolation
    assert a.get("/api/preferences").json()["order_count"] == 1
    assert b.get("/api/preferences").json()["order_count"] == 0

    # SSE event isolation (User B receives empty cart & no order, never User A's address/order)
    with b.stream("GET", "/api/events") as stream:
        for line in stream.iter_lines():
            if line.startswith("data: "):
                ev = json.loads(line[6:])
                assert ev["order"] is None
                assert ev["cart"]["items"] == []
                assert "User A Secret St" not in line
                break
