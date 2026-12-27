"""Phase 13 regression tests: location validation, constraint isolation & no state leakage."""

from __future__ import annotations

from constraints import detect_requested_city, extract_turn_constraints, merge_constraints, OrderConstraints
from tests.conftest import chat_turn


def _view_cart(c):
    return c.post("/api/view_cart/invoke", json={}).raise_for_status().json()


def test_detect_requested_city_supported_and_unsupported():
    assert detect_requested_city("Suggest spicy veg under ₹300 in Hyderabad") == ("Hyderabad", True)
    assert detect_requested_city("Order dosa in Bangalore") == ("Bengaluru", True)
    assert detect_requested_city("Order dosa in Kolkata") == ("Kolkata", False)
    assert detect_requested_city("Deliver in Jaipur please") == ("Jaipur", False)
    assert detect_requested_city("veg food within 30 minutes") == (None, True)
    assert detect_requested_city("keep that in mind") == (None, True)


def test_rejected_hyderabad_search_does_not_leak_budget_or_spice_into_bengaluru(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})

    # Turn 1: mismatched city MUST be rejected without persisting ₹299 or spicy
    r1, e1 = chat_turn(c, "Suggest me a spicy vegetarian meal under ₹300 in Hyderabad.")
    assert r1["kind"] == "clarify"
    assert "bengaluru" in r1["text"].lower()
    assert "search_restaurants" not in [e["tool"] for e in e1]
    assert "add_to_cart" not in [e["tool"] for e in e1]
    assert _view_cart(c)["limit"] is None
    assert _view_cart(c)["items"] == []

    # Turn 2: fresh search MUST use price < 500 (NOT clamped to 299!) and NOT require spicy >= 4
    r2, e2 = chat_turn(c, "I want vegetarian food under ₹500 delivered within 30 minutes. I am allergic to peanuts.")
    recs = r2.get("recommendations") or []
    assert recs, "Expected matching Bengaluru options"
    search_calls = [e["args"] for e in e2 if e["tool"] == "search_restaurants"]
    assert search_calls, "Expected search_restaurants call"
    last_search = search_calls[-1]
    assert last_search.get("max_price") == 499, f"Leaked stale budget: {last_search}"
    assert last_search.get("min_spice") in (None, 0), f"Leaked stale spice: {last_search}"
    assert last_search.get("max_eta") == 30
    assert "peanut" in (last_search.get("exclude_allergens") or [])


def test_unsupported_city_does_not_mutate_cart_or_leak_constraints(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500})
    r1, _ = chat_turn(c, "Show me spicy food under ₹200 in Kolkata")
    assert r1["kind"] == "refuse"
    assert "kolkata" in r1["text"].lower() or "bengaluru" in r1["text"].lower()
    assert _view_cart(c)["limit"] is None
    assert _view_cart(c)["items"] == []


def test_rejected_search_preserves_valid_existing_recommendations(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    r1, _ = chat_turn(c, "Show me three vegetarian options")
    recs = r1["recommendations"]
    assert recs

    # Rejected location search must NOT erase valid recommendations
    r2, _ = chat_turn(c, "Suggest spicy food under ₹100 in Hyderabad")
    assert r2["kind"] == "clarify"

    # Selecting first valid recommendation still works using Bengaluru recs
    r3, _ = chat_turn(c, "Add the first one")
    assert r3["kind"] == "preview"
    assert r3["cart"]["items"][0]["id"] == recs[0]["id"]


def test_non_monetary_numbers_are_never_parsed_as_budget():
    for text in (
        "within 30 minutes",
        "delivered in 25 mins",
        "order 2 dosas",
        "make it 3 portions",
        "rating above 4.5",
        "cancel order #12345",
        "track order ab1234cd56",
    ):
        c, _ = extract_turn_constraints(text)
        assert c.max_total is None, f"Misinterpreted money in: {text!r} -> {c.max_total}"


def test_budget_operators_under_vs_within_vs_change():
    c1, _ = extract_turn_constraints("under ₹300")
    assert c1.max_total == 299 and c1.total_inclusive is False
    c2, _ = extract_turn_constraints("within ₹300")
    assert c2.max_total == 300 and c2.total_inclusive is True
    c3, m3 = extract_turn_constraints("change my budget to ₹500")
    assert c3.max_total == 500 and m3["budget_revised"] is True

    # Fresh search replaces stale budget while keeping conversation allergy
    prof = {"city": "Bengaluru", "diet": "veg", "allergens": []}
    saved = OrderConstraints(max_total=299, min_spice=4, max_spice=5, excluded_allergens=["dairy"])
    fresh_c, fresh_m = extract_turn_constraints("veg food under ₹500 within 30 minutes")
    merged = merge_constraints(prof, saved, fresh_c, meta=fresh_m, is_fresh_search=True)
    assert merged.max_total == 499
    assert merged.min_spice is None
    assert "dairy" in merged.excluded_allergens


def test_budget_change_preserves_allergy_restrictions(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    chat_turn(c, "I want vegetarian food under ₹500 without dairy")
    r2, e2 = chat_turn(c, "Actually, change my budget to ₹250 and suggest something else.")
    recs = r2.get("recommendations") or []
    assert recs
    assert all(r["price"] <= 250 for r in recs)
    assert all("peanut" not in r["allergens"] and "dairy" not in r["allergens"] for r in recs)
    # Profile itself must NOT have been silently mutated with conversation-only dairy allergy
    prof = c.get("/api/profile").raise_for_status().json()
    assert prof["allergens"] == ["peanut"]


def test_explicit_budget_increase_and_decrease(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500})
    r1, _ = chat_turn(c, "Suggest vegetarian food under ₹200")
    assert all(r["price"] < 200 for r in r1["recommendations"])
    r2, _ = chat_turn(c, "Actually, change my budget to ₹450 and suggest something else.")
    assert r2["recommendations"]
    assert all(r["price"] <= 450 for r in r2["recommendations"])
    r3, _ = chat_turn(c, "Actually, change my budget to ₹150 and suggest something else.")
    assert r3["recommendations"]
    assert all(r["price"] <= 150 for r in r3["recommendations"])


def test_conflicting_allergy_in_cart_blocks_checkout(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    r1, _ = chat_turn(c, "Order paneer")
    assert r1["kind"] == "preview"
    r2, _ = chat_turn(c, "without dairy")
    assert r2["kind"] == "refuse"
    cart = _view_cart(c)
    assert cart["can_checkout"] is False
    assert any("dairy" in msg.lower() for msg in cart["conflicts"])
