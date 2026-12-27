"""Phase 13 regression tests: conversation state transitions, isolation & LLM safety."""

from __future__ import annotations

from genie.conversation import VALID_STAGES, build_state_snapshot
from tests.conftest import chat_turn


def test_valid_lifecycle_stages_present():
    required = {
        "IDLE", "BROWSING", "AWAITING_SELECTION", "CART_ACTIVE",
        "AWAITING_CONFIRMATION", "AWAITING_SECOND_CONFIRMATION",
        "ORDER_PLACED", "ORDER_TRACKING", "ORDER_CANCELLED", "ORDER_DELIVERED",
    }
    assert required.issubset(VALID_STAGES)


def test_state_snapshot_strips_secrets_and_separates_allergens():
    snap = build_state_snapshot(
        conversation_id="conv_1",
        stage="AWAITING_CONFIRMATION",
        profile={"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"]},
        filters={"cap": 499, "exclude_allergens": ["peanut", "dairy"], "max_eta": 30},
        recommendations=[{"id": "D1", "name": "Pani Puri"}],
        pending_confirmation=True,
        last_intent="PREVIEW_ORDER",
    )
    assert snap["current_stage"] == "AWAITING_CONFIRMATION"
    assert snap["active_constraints"]["allergens"] == ["dairy", "peanut"]
    assert snap["active_constraints"]["budget"] == 499
    assert snap["active_constraints"]["maximum_eta"] == 30
    assert snap["pending_confirmation"] is True
    assert "confirmation_id" not in str(snap).lower()


def test_end_to_end_stage_transitions_and_cross_user_isolation(make_client):
    alice = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    bob = make_client({"city": "Hyderabad", "diet": "nonveg", "allergens": [], "budget": 800})

    r1, _ = chat_turn(alice, "Suggest vegetarian food under ₹500 within 30 minutes")
    assert r1["stage"] == "AWAITING_SELECTION"

    r2, _ = chat_turn(alice, "Add the cheapest matching item to my cart")
    assert r2["stage"] == "AWAITING_CONFIRMATION"
    assert r2["confirmation_id"]

    # Bob's state & conversation must be completely isolated from Alice
    b_cart = bob.post("/api/view_cart/invoke", json={}).raise_for_status().json()
    assert b_cart["items"] == []
    b_convs = bob.get("/api/conversations").raise_for_status().json()["conversations"]
    assert all(conv["id"] != r2["conversation_id"] for conv in b_convs)

    # Alice places order
    r3, _ = chat_turn(alice, "Yes", r2["confirmation_id"])
    assert r3["stage"] == "ORDER_PLACED"
    assert r3["kind"] == "ordered"

    # Alice cancels while PLACED
    r4, _ = chat_turn(alice, "Cancel my order")
    assert r4["stage"] == "ORDER_CANCELLED"
    assert r4["order"]["status"] == "CANCELLED"
