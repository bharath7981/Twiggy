"""Category C: Budget and spending limit guardrail tests."""

from __future__ import annotations

from tests.conftest import chat_turn


def test_exclusive_vs_inclusive_budget_boundaries(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    # D0001 costs ₹343
    r_under = c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1, "max_total": 342})
    assert r_under.status_code == 400 and r_under.json().get("code") == "BUDGET_EXCEEDED"
    r_exact = c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1, "max_total": 343})
    assert r_exact.status_code == 200 and r_exact.json()["total"] == 343


def test_double_it_respects_new_budget_and_preserves_cart(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "Order paneer")
    assert r1["kind"] == "preview"
    old_qty = r1["cart"]["items"][0]["quantity"]
    r2, _ = chat_turn(c, "double it under ₹100")
    assert r2["kind"] == "refuse"
    cart = c.post("/api/view_cart/invoke", json={}).json()
    assert cart["items"][0]["quantity"] == old_qty
    assert cart["can_checkout"] is False


def test_explicit_budget_revision_replaces_prior_cap(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "order dosa under ₹350")
    if r1["kind"] == "preview":
        # Explicitly raising the budget must replace the prior cap
        r2, _ = chat_turn(c, "actually make the budget ₹1000")
        assert r2["kind"] == "preview"
        cart = c.post("/api/view_cart/invoke", json={}).json()
        assert cart["limit"] == 1000


def test_hard_max_total_cannot_be_bypassed_by_second_confirm(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
    # Add 1 × D0001 (₹343), preview
    c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    # Now impose hard cap ₹200 via chat
    r, _ = chat_turn(c, "under ₹200")
    assert r["kind"] == "refuse"
    assert c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).status_code == 400
    assert c.post("/api/preview_order/invoke", json={}).status_code == 400


def test_per_item_price_limit_parsed_separately(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 2000})
    r, _ = chat_turn(c, "order 2 dosas under ₹300 each")
    if r["kind"] == "preview":
        assert all(i["price"] < 300 for i in r["cart"]["items"])
    else:
        assert r["kind"] in ("refuse", "clarify")


def test_zero_and_negative_budget_rejected(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r, _ = chat_turn(c, "order dosa under ₹0")
    assert r["kind"] == "refuse"
    assert not c.post("/api/view_cart/invoke", json={}).json()["items"]
