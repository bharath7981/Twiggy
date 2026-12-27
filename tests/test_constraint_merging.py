"""Category C (ETA/Spice) and constraint merging unit tests."""

from __future__ import annotations

from constraints import OrderConstraints, classify_confirmation, extract_turn_constraints, merge_constraints
from guardrails import validate_eta, validate_spice
from tests.conftest import chat_turn


def test_eta_number_not_confused_with_quantity(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r, _ = chat_turn(c, "spicy meal within 30 minutes")
    if r["kind"] == "preview":
        assert r["cart"]["items"][0]["quantity"] == 1
        assert r["cart"]["eta_minutes"] <= 30
    else:
        assert r["kind"] == "refuse"


def test_validate_eta_and_spice_direct():
    c = OrderConstraints(max_eta_minutes=30, min_spice=4, max_spice=5)
    assert validate_eta(30, c).allowed
    assert not validate_eta(31, c).allowed
    assert validate_spice({"id": "D1", "name": "Test", "spice_level": 4}, c).allowed
    assert not validate_spice({"id": "D1", "name": "Test", "spice_level": 2}, c).allowed


def test_constraint_merging_rules():
    prof = {"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500}
    saved = OrderConstraints(excluded_allergens=["dairy"], max_total=400, max_eta_minutes=30)
    curr, meta = extract_turn_constraints("make it two without soy under ₹250")
    merged = merge_constraints(prof, saved, curr, meta=meta)
    assert merged.excluded_allergens == ["dairy", "peanut", "soy"]
    assert merged.max_total == 249
    assert merged.max_eta_minutes == 30

    # Explicit revision replaces cap without dropping allergens
    curr2, meta2 = extract_turn_constraints("actually make the budget ₹700")
    merged2 = merge_constraints(prof, merged, curr2, meta=meta2)
    assert merged2.max_total == 700
    assert merged2.excluded_allergens == ["dairy", "peanut", "soy"]

    # Contradictory spice flagged
    curr3, _ = extract_turn_constraints("very spicy but mild dosa")
    assert curr3.contradictions

    # Diet cannot weaken saved veg -> nonveg
    curr4, meta4 = extract_turn_constraints("make it nonveg")
    merged4 = merge_constraints(prof, saved, curr4, meta=meta4)
    assert merged4.contradictions
    assert merged4.diet != "nonveg"


def test_conditional_confirmation_classification():
    for msg in ("yes, but make it two", "yes, without dairy", "haan, lekin do kar do", "yes under ₹200", "ok swap for dosa"):
        res = classify_confirmation(msg)
        assert res.kind == "conditional_yes", f"Expected conditional_yes for {msg!r}, got {res}"
    for msg in ("yes", "YES", "confirm order", "haan", "haan ji", "go ahead"):
        assert classify_confirmation(msg).kind == "explicit_yes"
    for msg in ("no", "nope", "nahi", "mat karo", "cancel checkout"):
        assert classify_confirmation(msg).kind == "explicit_no"
