"""Category E: High-value (> ₹2,000) and exact boundary confirmation tests."""

from __future__ import annotations

from tests.conftest import chat_turn


def test_exact_2000_single_confirmation(make_client, dataset):
    # Find an open Bengaluru veg dish whose price divides 2000 cleanly (e.g. ₹100 -> qty 20)
    open_blr = {r["id"] for r in dataset["restaurants"] if r["city"] == "Bengaluru" and r["is_open"]}
    dish = next(
        d for d in dataset["dishes"]
        if d["restaurant_id"] in open_blr and d["veg_type"] == "veg" and 2000 % d["price"] == 0 and 2000 // d["price"] <= 100
    )
    qty = 2000 // dish["price"]
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": dish["id"], "quantity": qty}).raise_for_status()
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    assert pv["total"] == 2000
    assert pv["requires_second_confirmation"] is False
    placed = c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status().json()
    assert placed["order"] is not None
    assert placed["requires_second_confirmation"] is False


def test_above_2000_requires_two_distinct_confirmations(make_client, dataset):
    open_blr = {r["id"] for r in dataset["restaurants"] if r["city"] == "Bengaluru" and r["is_open"]}
    dish = next(
        d for d in dataset["dishes"]
        if d["restaurant_id"] in open_blr and d["veg_type"] == "veg" and 2000 % d["price"] == 0 and (2000 // d["price"]) + 1 <= 100
    )
    qty = (2000 // dish["price"]) + 1
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": dish["id"], "quantity": qty}).raise_for_status()
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    assert pv["total"] > 2000
    assert pv["requires_second_confirmation"] is True

    # Stage 1 returns a new key and does NOT place order
    s1 = c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status().json()
    assert s1["requires_second_confirmation"] is True
    assert s1["order"] is None
    assert s1["confirmation_id"] != pv["confirmation_id"]

    # Reusing stage 1 key fails
    assert c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).status_code == 400
    # Stage 2 completes order
    s2 = c.post("/api/place_order/invoke", json={"confirmation_id": s1["confirmation_id"]}).raise_for_status().json()
    assert s2["order"]["total"] == pv["total"]
    # Reusing stage 2 key fails
    assert c.post("/api/place_order/invoke", json={"confirmation_id": s1["confirmation_id"]}).status_code == 400


def test_high_value_chat_flow_and_conditional_stage2(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "order 10 dosas")
    assert r1["kind"] == "preview" and r1["cart"]["total"] > 2000
    r2, _ = chat_turn(c, "yes", r1["confirmation_id"])
    assert r2["kind"] == "again"
    # Saying "yes, but make it two" at stage 2 must NOT place the ₹2000+ order!
    r3, _ = chat_turn(c, "yes, but make it two", r2["confirmation_id"])
    assert r3["kind"] == "preview"
    assert r3["cart"]["items"][0]["quantity"] == 2
    assert c.post("/api/track_order/invoke", json={}).status_code == 400
