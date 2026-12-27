"""Intent classification, reference resolution, clarification resumption & comparative searches."""

from __future__ import annotations

from genie.intents import classify_intent, resolve_reference
from genie.providers import estimate_cost
from tests.conftest import chat_turn


def test_resolve_references():
    recs = [
        {"id": "D1", "name": "A", "price": 300, "eta_minutes": 30, "rating": 4.2},
        {"id": "D2", "name": "B", "price": 180, "eta_minutes": 25, "rating": 4.8},
        {"id": "D3", "name": "C", "price": 240, "eta_minutes": 18, "rating": 4.0},
    ]
    assert resolve_reference("the first one", recs)["id"] == "D1"
    assert resolve_reference("the second one", recs)["id"] == "D2"
    assert resolve_reference("the last one", recs)["id"] == "D3"
    assert resolve_reference("cheapest", recs)["id"] == "D2"
    assert resolve_reference("fastest", recs)["id"] == "D3"
    assert resolve_reference("highest rated", recs)["id"] == "D2"


def test_classify_intent_variants():
    assert classify_intent("yes").intent == "CONFIRM_ORDER"
    assert classify_intent("yes, but make it two").intent == "MODIFY_CONSTRAINTS"
    assert classify_intent("show me veg options").intent == "RECOMMEND_FOOD"
    assert classify_intent("make it two").intent == "SET_QUANTITY"
    assert classify_intent("add one more").intent == "INCREASE_QUANTITY"
    assert classify_intent("reduce it by one").intent == "DECREASE_QUANTITY"
    assert classify_intent("my usual").intent == "GET_USUAL"
    assert classify_intent("cancel my order").intent == "CANCEL_ORDER"
    assert classify_intent("track my order").intent == "TRACK_ORDER"


def test_estimate_cost_unknown_model_is_honest():
    cost, status = estimate_cost("gemini-3.5-flash", 100, 50)
    assert cost is None and status == "unknown"
    cost2, status2 = estimate_cost("gemini-2.5-flash", 1000, 1000)
    assert cost2 is not None and cost2 > 0 and status2 == "estimated_live"
    cost0, status0 = estimate_cost("planner-v3", 0, 0)
    assert cost0 == 0.0 and status0 == "no_provider_calls"


def test_quantity_clarification_resumes_with_dish(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "Make it two")
    assert r1["kind"] == "clarify"
    assert "2" in r1["text"] or "two" in r1["text"].lower()
    r2, _ = chat_turn(c, "Masala dosa")
    assert r2["kind"] == "preview"
    assert r2["cart"]["items"][0]["quantity"] == 2


def test_show_options_and_pick_second_without_mutating_first(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "Show me three vegetarian options")
    assert r1["kind"] == "clarify"
    recs = r1.get("recommendations", [])
    assert len(recs) >= 2
    assert c.post("/api/view_cart/invoke", json={}).json()["items"] == []
    r2, _ = chat_turn(c, "The second one")
    assert r2["kind"] == "preview"
    assert r2["cart"]["items"][0]["id"] == recs[1]["id"]


def test_clarification_retention_something_nice(make_client):
    c = make_client({"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "Something nice")
    assert r1["kind"] == "clarify"
    r2, _ = chat_turn(c, "Vegetarian")
    assert r2["kind"] == "preview"
    assert all(i["veg_type"] == "veg" for i in r2["cart"]["items"])


def test_something_cheaper_followup(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "Show me South Indian food")
    assert r1["kind"] == "clarify" and r1.get("recommendations")
    first_price = r1["recommendations"][0]["price"]
    r2, _ = chat_turn(c, "Something cheaper")
    if r2.get("recommendations"):
        assert all(rec["price"] < first_price for rec in r2["recommendations"])
    else:
        assert r2["kind"] in ("refuse", "clarify")


def test_my_usual_with_no_history_explains_cleanly(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r, _ = chat_turn(c, "Order my usual")
    assert r["kind"] == "clarify"
    assert "past orders" in r["text"].lower()
