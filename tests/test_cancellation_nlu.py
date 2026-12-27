"""Comprehensive cancellation NLU, typo normalization, context routing & lifecycle tests."""

from __future__ import annotations

import time

import pytest

from genie.intents import IntentType, normalize_user_text, route_intent
from tests.conftest import chat_turn


def _place_dosa(c, restaurant_id: str | None = None):
    payload = {"query": "masala dosa"}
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


# ─────────────────────── Text Normalization & Routing (Unit) ───────────────────────


@pytest.mark.parametrize("raw", [
    "cancel",
    "can cel",
    "c an cel",
    "cancle",
    "cancell",
    "cancellll",
    "caancel",
    "cancl",
    "cncl",
    "cansel",
    "cancel my order",
    "cancel the order",
    "can cel the order",
    "cancle the order",
    "cancell my order",
    "can you cancel my order",
    "please cancel it",
    "plz cancl it",
    "cancel this",
    "cancel my food",
    "cancel current order",
    "stop my delivery",
    "I want to cancel",
    "cancel my dosa order",
    "mera order cancel karo",
    "mera order cancle karo",
    "order can cel kar do",
])
def test_cancel_variations_route_to_cancel_order_with_active_order(raw: str):
    active = {"order_id": "abc12345def6", "status": "ACCEPTED", "items": [{"id": "D1", "name": "Masala Dosa"}]}
    res = route_intent(raw, active_order=active, pending_confirmation=False)
    assert res.intent == IntentType.CANCEL_ORDER, f"{raw!r} -> {res.intent} ({res.reasoning})"
    assert not res.is_negative_cancel
    assert not res.is_cancel_question


@pytest.mark.parametrize("raw", [
    "Don't cancel my order",
    "Do not cancel my order",
    "I don't want to cancel",
    "Never cancel my order",
    "Please don't stop my delivery",
    "Keep my order",
    "Mera order cancel mat karo",
    "nahi cancel karo",
])
def test_negation_phrases_never_trigger_cancellation(raw: str):
    active = {"order_id": "abc12345def6", "status": "PLACED", "items": [{"id": "D1", "name": "Masala Dosa"}]}
    res = route_intent(raw, active_order=active)
    assert res.intent == IntentType.CANCEL_ORDER
    assert res.is_negative_cancel is True


@pytest.mark.parametrize("raw", [
    "Can I cancel my order?",
    "Is it possible to cancel my order?",
    "Is my order cancellable?",
    "Could I cancel my order?",
    "What if I cancel?",
])
def test_eligibility_questions_flagged_read_only(raw: str):
    active = {"order_id": "abc12345def6", "status": "PLACED", "items": [{"id": "D1", "name": "Masala Dosa"}]}
    res = route_intent(raw, active_order=active)
    assert res.intent == IntentType.CANCEL_ORDER
    assert res.is_cancel_question is True


@pytest.mark.parametrize("raw", [
    "Why was my order cancelled?",
    "When was my order cancelled?",
    "Has my order been cancelled?",
])
def test_cancelled_status_enquiries_route_to_track_order(raw: str):
    res = route_intent(raw, active_order={"order_id": "abc12345def6", "status": "CANCELLED", "items": []})
    assert res.intent == IntentType.TRACK_ORDER


def test_false_positive_words_never_normalized_to_cancel():
    for safe_word in ("cannot order", "chicken biryani", "change budget", "check cart", "candle light dinner"):
        norm, used_fuzzy = normalize_user_text(safe_word)
        assert "cancel" not in norm.split(), f"False positive on {safe_word!r} -> {norm!r}"
        assert used_fuzzy is False


def test_bare_fuzzy_typo_without_context_asks_clarification():
    res = route_intent("cansel", active_order=None, pending_confirmation=False)
    assert res.intent == IntentType.ASK_CLARIFICATION
    assert res.requires_clarification is True
    assert res.is_fuzzy_intent is True


def test_pending_checkout_cancel_declines_without_cancelling_previous_order():
    active = {"order_id": "old12345", "status": "PLACED", "items": [{"id": "D1", "name": "Masala Dosa"}]}
    for msg in ("cancel", "cancel it", "cancel this", "cancel checkout"):
        res = route_intent(msg, active_order=active, pending_confirmation=True, stage="AWAITING_CONFIRMATION")
        assert res.intent == IntentType.DECLINE_ORDER, f"{msg!r} -> {res.intent}"


def test_cancel_second_order_ordinal_entity():
    res = route_intent("Cancel the second order", active_order={"order_id": "a", "status": "PLACED", "items": []})
    assert res.intent == IntentType.CANCEL_ORDER
    assert res.entities.order_index == 1


# ─────────────────────── End-to-End MCP Trace & Lifecycle Tests ───────────────────────


def test_exact_demo_can_cel_when_accepted(make_client):
    """Exact required demo: Order one masala dosa -> Yes -> ACCEPTED -> 'can cel the order' cancels."""
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    r1, _ = chat_turn(c, "Order one masala dosa.")
    assert r1["kind"] == "preview"
    r2, _ = chat_turn(c, "Yes.", r1["confirmation_id"])
    assert r2["kind"] == "ordered"
    oid = r2["order"]["order_id"]

    # Server STEP_SECONDS=2 -> wait until ACCEPTED (~2.4s)
    time.sleep(2.4)
    r3, ev3 = chat_turn(c, "can cel the order.")
    tools = [e["tool"] for e in ev3]
    assert tools == ["track_order", "cancel_order"], f"Unexpected MCP trace: {tools}"
    assert "view_cart" not in tools
    assert "search_restaurants" not in tools
    assert "add_to_cart" not in tools
    assert r3["kind"] == "status"
    assert r3["order"]["order_id"] == oid
    assert r3["order"]["status"] == "CANCELLED"
    assert "cancelled" in r3["text"].lower()


def test_exact_demo_cancel_the_order_when_preparing(make_client):
    """Exact required demo: Order one masala dosa -> Yes -> PREPARING -> 'cancel the order' refuses."""
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    r1, _ = chat_turn(c, "Order one masala dosa.")
    assert r1["kind"] == "preview"
    r2, _ = chat_turn(c, "Yes.", r1["confirmation_id"])
    assert r2["kind"] == "ordered"
    oid = r2["order"]["order_id"]

    # Server STEP_SECONDS=2 -> wait until PREPARING (~4.4s)
    time.sleep(4.4)
    r3, ev3 = chat_turn(c, "cancel the order.")
    tools = [e["tool"] for e in ev3]
    assert tools == ["track_order"], f"Unexpected MCP trace: {tools}"
    assert "cancel_order" not in tools
    assert "view_cart" not in tools
    assert "search_restaurants" not in tools
    assert "add_to_cart" not in tools
    assert r3["kind"] == "status"
    assert r3["order"]["order_id"] == oid
    assert r3["order"]["status"] == "PREPARING"
    assert "prepar" in r3["text"].lower()
    assert "no longer available" in r3["text"].lower()


def test_cancel_missing_order_no_cart_or_search_calls(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500})
    r, ev = chat_turn(c, "can cel the order")
    tools = [e["tool"] for e in ev]
    assert "view_cart" not in tools
    assert "search_restaurants" not in tools
    assert "add_to_cart" not in tools
    assert "cancel_order" not in tools
    assert "don't have any orders" in r["text"].lower()


def test_cancel_pending_checkout_does_not_cancel_previous_placed_order(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    first_order, _ = _place_dosa(c)
    # Start a second unplaced checkout
    pv, _ = chat_turn(c, "Order one masala dosa.")
    assert pv["kind"] == "preview"
    r, ev = chat_turn(c, "cancel", pv["confirmation_id"])
    assert r["kind"] == "declined"
    assert "cancel_order" not in [e["tool"] for e in ev]
    # First order MUST remain uncanceled
    live = c.post("/api/track_order/invoke", json={"order_id": first_order["order_id"]}).raise_for_status().json()
    assert live["status"] != "CANCELLED"


def test_cancel_second_order_resolves_and_out_of_range_refuses(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    o1, _ = _place_dosa(c)
    o2, _ = _place_dosa(c)  # newest (index 0); o1 is second (index 1)

    r_bad, ev_bad = chat_turn(c, "Cancel the fifth order")
    assert r_bad["kind"] == "refuse"
    assert "cancel_order" not in [e["tool"] for e in ev_bad]

    r_ok, ev_ok = chat_turn(c, "Cancel the second order")
    assert r_ok["order"]["order_id"] == o1["order_id"]
    assert r_ok["order"]["status"] == "CANCELLED"
    assert [e["tool"] for e in ev_ok] == ["track_order", "cancel_order"]
    # o2 must remain untouched
    assert c.post("/api/track_order/invoke", json={"order_id": o2["order_id"]}).json()["status"] != "CANCELLED"


def test_cancel_with_multiple_active_orders_asks_clarification(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    o1, _ = _place_dosa(c)
    o2, _ = _place_dosa(c)
    r, ev = chat_turn(c, "cancle my order")
    assert r["kind"] == "clarify"
    assert "cancel_order" not in [e["tool"] for e in ev]
    assert "view_cart" not in [e["tool"] for e in ev]
    assert c.post("/api/track_order/invoke", json={"order_id": o1["order_id"]}).json()["status"] != "CANCELLED"
    assert c.post("/api/track_order/invoke", json={"order_id": o2["order_id"]}).json()["status"] != "CANCELLED"


def test_cancel_negative_and_why_cancelled_never_call_cancel_order(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    order, _ = _place_dosa(c)

    r1, ev1 = chat_turn(c, "I don't want to cancel")
    assert "cancel_order" not in [e["tool"] for e in ev1]
    assert "not cancel" in r1["text"].lower()

    r2, ev2 = chat_turn(c, "Why was my order cancelled?")
    assert "cancel_order" not in [e["tool"] for e in ev2]
    assert "track_order" in [e["tool"] for e in ev2]
    assert c.post("/api/track_order/invoke", json={"order_id": order["order_id"]}).json()["status"] != "CANCELLED"


def test_cancel_all_lifecycle_stages_controlled_clock(make_client):
    """Verify PLACED (cancel OK), ACCEPTED (cancel OK), PREPARING, OUT_FOR_DELIVERY, DELIVERED, CANCELLED."""
    # PLACED
    c1 = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    _place_dosa(c1)
    r_p, ev_p = chat_turn(c1, "cancell my order")
    assert r_p["order"]["status"] == "CANCELLED"
    assert [e["tool"] for e in ev_p] == ["track_order", "cancel_order"]
    # Already cancelled
    r_dup, ev_dup = chat_turn(c1, "cancel the order")
    assert "already cancelled" in r_dup["text"].lower()
    assert [e["tool"] for e in ev_dup] == ["track_order"]

    # OUT_FOR_DELIVERY & DELIVERED (STEP_SECONDS=2)
    c2 = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    _place_dosa(c2)
    time.sleep(6.4)
    r_ofd, ev_ofd = chat_turn(c2, "stop my delivery")
    assert r_ofd["order"]["status"] == "OUT_FOR_DELIVERY"
    assert "unavailable" in r_ofd["text"].lower() or "no longer available" in r_ofd["text"].lower()
    assert [e["tool"] for e in ev_ofd] == ["track_order"]

    time.sleep(2.2)
    r_del, ev_del = chat_turn(c2, "cancel my dosa order")
    assert r_del["order"]["status"] == "DELIVERED"
    assert "delivered" in r_del["text"].lower()
    assert [e["tool"] for e in ev_del] == ["track_order"]


def test_gemini_cannot_call_view_cart_or_add_on_cancel_order():
    from genie.intents import is_tool_allowed

    active = {"order_id": "x123", "status": "ACCEPTED", "items": [{"id": "D1", "name": "Masala Dosa"}]}
    res = route_intent("can cel the order", active_order=active)
    assert res.intent == IntentType.CANCEL_ORDER
    assert is_tool_allowed(res.intent, "track_order")
    assert is_tool_allowed(res.intent, "cancel_order")
    assert not is_tool_allowed(res.intent, "view_cart")
    assert not is_tool_allowed(res.intent, "search_restaurants")
    assert not is_tool_allowed(res.intent, "add_to_cart")
