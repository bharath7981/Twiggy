"""Phase 13 regression tests: natural-language named order cancellation & lifecycle rules."""

from __future__ import annotations

import time

from tests.conftest import chat_turn


def _place_dish(c, query: str, restaurant_id: str | None = None):
    payload = {"query": query}
    if restaurant_id:
        payload["restaurant_id"] = restaurant_id
    res = c.post("/api/search_restaurants/invoke", json=payload).raise_for_status().json()
    dish = res["restaurants"][0]["dishes"][0]
    c.post("/api/add_to_cart/invoke", json={"dish_id": dish["id"], "quantity": 1}).raise_for_status()
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    out = c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status().json()
    if out.get("requires_second_confirmation"):
        out = c.post("/api/place_order/invoke", json={"confirmation_id": out["confirmation_id"]}).raise_for_status().json()
    return out["order"], dish


def test_cancel_panipuri_by_name_when_placed(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    order, _ = _place_dish(c, "Pani Puri", restaurant_id="R109")
    reply, events = chat_turn(c, "Can you cancel panipuri order?")
    assert reply["kind"] == "status"
    assert "cancelled" in reply["text"].lower()
    assert reply["order"]["order_id"] == order["order_id"]
    assert reply["order"]["status"] == "CANCELLED"
    assert "cancel_order" in [e["tool"] for e in events]


def test_cancel_hinglish_phrase(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    order, _ = _place_dish(c, "Pani Puri", restaurant_id="R109")
    reply, _ = chat_turn(c, "Mera order cancel karo")
    assert reply["order"]["order_id"] == order["order_id"]
    assert reply["order"]["status"] == "CANCELLED"


def test_cancel_by_explicit_order_id_and_wrong_id_refusal(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    order, _ = _place_dish(c, "Pani Puri", restaurant_id="R109")
    bad, bad_ev = chat_turn(c, "Cancel order #deadbeef12")
    assert bad["kind"] == "refuse"
    assert "cancel_order" not in [e["tool"] for e in bad_ev]

    ok, _ = chat_turn(c, f"Cancel order #{order['order_id']}")
    assert ok["order"]["status"] == "CANCELLED"


def test_negative_cancel_never_cancels_order(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    order, _ = _place_dish(c, "Pani Puri", restaurant_id="R109")
    reply, events = chat_turn(c, "Don't cancel my order")
    assert "cancel_order" not in [e["tool"] for e in events]
    assert "not cancel" in reply["text"].lower()
    live = c.post("/api/track_order/invoke", json={"order_id": order["order_id"]}).raise_for_status().json()
    assert live["status"] != "CANCELLED"


def test_cancel_eligibility_question_does_not_cancel(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    order, _ = _place_dish(c, "Pani Puri", restaurant_id="R109")
    reply, events = chat_turn(c, "Can I cancel my order?")
    assert "cancel_order" not in [e["tool"] for e in events]
    assert reply["kind"] == "clarify"
    assert "yes" in reply["text"].lower()
    live = c.post("/api/track_order/invoke", json={"order_id": order["order_id"]}).raise_for_status().json()
    assert live["status"] in ("PLACED", "ACCEPTED")


def test_cancel_nonexistent_dish_never_cancels_other_order(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    order, _ = _place_dish(c, "Pani Puri", restaurant_id="R109")
    reply, events = chat_turn(c, "Cancel the masala dosa I ordered")
    assert reply["kind"] == "refuse"
    assert "cancel_order" not in [e["tool"] for e in events]
    live = c.post("/api/track_order/invoke", json={"order_id": order["order_id"]}).raise_for_status().json()
    assert live["status"] != "CANCELLED"


def test_partial_cancellation_multi_item_order_refused_with_clarification(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    res = c.post("/api/search_restaurants/invoke", json={"restaurant_id": "R109"}).raise_for_status().json()
    dishes = res["restaurants"][0]["dishes"]
    pp = next(d for d in dishes if "Pani Puri" in d["name"])
    pb = next(d for d in dishes if "Pav Bhaji" in d["name"])
    c.post("/api/add_to_cart/invoke", json={"dish_id": pp["id"], "quantity": 1}).raise_for_status()
    c.post("/api/add_to_cart/invoke", json={"dish_id": pb["id"], "quantity": 1}).raise_for_status()
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    order = c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status().json()["order"]

    reply, events = chat_turn(c, "Cancel the Pani Puri")
    assert reply["kind"] == "clarify"
    assert "partial cancellation" in reply["text"].lower()
    assert "cancel_order" not in [e["tool"] for e in events]
    live = c.post("/api/track_order/invoke", json={"order_id": order["order_id"]}).raise_for_status().json()
    assert live["status"] != "CANCELLED"


def test_ambiguous_multiple_cancellable_orders_asks_which_id(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    o1, _ = _place_dish(c, "Pani Puri", restaurant_id="R109")
    o2, _ = _place_dish(c, "Masala Dosa")
    reply, events = chat_turn(c, "Cancel my order")
    assert reply["kind"] == "clarify"
    assert "multiple" in reply["text"].lower()
    assert "cancel_order" not in [e["tool"] for e in events]
    # Both orders remain uncanceled
    assert c.post("/api/track_order/invoke", json={"order_id": o1["order_id"]}).json()["status"] != "CANCELLED"
    assert c.post("/api/track_order/invoke", json={"order_id": o2["order_id"]}).json()["status"] != "CANCELLED"


def test_cancel_lifecycle_preparing_out_for_delivery_delivered_and_already_cancelled(make_client):
    # Test server runs with STEP_SECONDS=2 -> PLACED(0-2), ACCEPTED(2-4), PREPARING(4-6), OUT_FOR_DELIVERY(6-8), DELIVERED(8+)
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    order, _ = _place_dish(c, "Pani Puri", restaurant_id="R109")

    # Wait until PREPARING (~4.5s)
    time.sleep(4.5)
    r_prep, ev_prep = chat_turn(c, "Can you cancel panipuri order?")
    assert r_prep["order"]["status"] == "PREPARING"
    assert "prepar" in r_prep["text"].lower()
    assert "cancel_order" not in [e["tool"] for e in ev_prep]

    # Wait until OUT_FOR_DELIVERY (~6.5s total)
    time.sleep(2.1)
    r_ofd, _ = chat_turn(c, "Can you cancel panipuri order?")
    assert r_ofd["order"]["status"] == "OUT_FOR_DELIVERY"
    assert "out for delivery" in r_ofd["text"].lower()

    # Wait until DELIVERED (~8.5s total)
    time.sleep(2.2)
    r_del, _ = chat_turn(c, "Can you cancel panipuri order?")
    assert r_del["order"]["status"] == "DELIVERED"
    assert "delivered" in r_del["text"].lower()

    # Separate order: cancel while PLACED, then ask to cancel again
    order2, _ = _place_dish(c, "Pani Puri", restaurant_id="R109")
    r_ok, _ = chat_turn(c, f"Cancel order #{order2['order_id']}")
    assert r_ok["order"]["status"] == "CANCELLED"
    r_dup, _ = chat_turn(c, f"Cancel order #{order2['order_id']}")
    assert "already cancelled" in r_dup["text"].lower()
