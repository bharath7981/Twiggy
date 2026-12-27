"""Phase 13 regression tests: centralized 24-intent routing & tool permissions."""

from __future__ import annotations

import pytest

from genie.intents import INTENT_TOOL_PERMISSIONS, IntentType, is_tool_allowed, route_intent


def test_all_24_intents_have_permission_entries():
    expected = {
        "GREETING", "SEARCH_FOOD", "RECOMMEND_FOOD", "REFINE_SEARCH",
        "CHANGE_BUDGET", "CHANGE_LOCATION", "SELECT_RECOMMENDATION",
        "ADD_TO_CART", "REMOVE_FROM_CART", "UPDATE_QUANTITY", "REPLACE_ITEM",
        "VIEW_CART", "CLEAR_CART", "PREVIEW_ORDER", "CONFIRM_ORDER",
        "DECLINE_ORDER", "TRACK_ORDER", "CANCEL_ORDER", "VIEW_ORDER_HISTORY",
        "REORDER", "UPDATE_PREFERENCES", "ALLERGY_UPDATE", "ASK_CLARIFICATION",
        "UNKNOWN",
    }
    assert {i.value for i in IntentType} == expected
    for it in IntentType:
        assert it in INTENT_TOOL_PERMISSIONS


@pytest.mark.parametrize("text", [
    "Place panipuri order",
    "Place my Pani Puri order",
    "Order this",
    "Proceed with my order",
    "Checkout",
    "Place this order",
    "Confirm my food",
    "Book it",
    "Go ahead with this",
])
def test_checkout_phrases_route_to_preview_order_and_forbid_search_add(text: str):
    res = route_intent(text, profile={"city": "Bengaluru", "diet": "veg"}, cart_items=[{"id": "D1", "name": "Pani Puri (Special)"}])
    assert res.intent == IntentType.PREVIEW_ORDER
    assert res.requires_confirmation is True
    assert is_tool_allowed(res.intent, "view_cart")
    assert is_tool_allowed(res.intent, "preview_order")
    assert not is_tool_allowed(res.intent, "search_restaurants")
    assert not is_tool_allowed(res.intent, "add_to_cart")
    assert not is_tool_allowed(res.intent, "place_order")


@pytest.mark.parametrize("text", [
    "Cancel my order",
    "Can you cancel panipuri order?",
    "Cancel the Pani Puri",
    "Please cancel my latest order",
    "Stop my food delivery",
    "Cancel order #12345",
    "I don't want this order anymore",
    "Cancel the biryani I ordered",
    "Can you cancel my previous order?",
    "Mera order cancel karo",
])
def test_natural_cancellation_phrases_route_to_cancel_order(text: str):
    res = route_intent(text, profile={"city": "Bengaluru", "diet": "veg"})
    assert res.intent == IntentType.CANCEL_ORDER
    assert not res.is_negative_cancel
    assert not is_tool_allowed(res.intent, "add_to_cart")
    assert not is_tool_allowed(res.intent, "search_restaurants")


def test_negative_cancellation_and_eligibility_question_flags():
    neg = route_intent("Don't cancel my order")
    assert neg.intent == IntentType.CANCEL_ORDER
    assert neg.is_negative_cancel is True

    neg2 = route_intent("Do not stop my order")
    assert neg2.intent == IntentType.CANCEL_ORDER
    assert neg2.is_negative_cancel is True

    q = route_intent("Can I cancel my order?")
    assert q.intent == IntentType.CANCEL_ORDER
    assert q.is_cancel_question is True


def test_order_id_extraction_for_cancel_and_track():
    r1 = route_intent("Cancel order #ab12cd34")
    assert r1.intent == IntentType.CANCEL_ORDER
    assert r1.entities.order_id == "ab12cd34"

    r2 = route_intent("Can you tell me my order status?")
    assert r2.intent == IntentType.TRACK_ORDER

    r3 = route_intent("Show my order history")
    assert r3.intent == IntentType.VIEW_ORDER_HISTORY


def test_location_mismatch_and_unsupported_city_route_to_change_location():
    r1 = route_intent(
        "Suggest me a spicy vegetarian meal under ₹300 in Hyderabad.",
        profile={"city": "Bengaluru", "diet": "veg"},
    )
    assert r1.intent == IntentType.CHANGE_LOCATION
    assert r1.entities.city == "Hyderabad"
    assert r1.entities.city_supported is True
    assert not is_tool_allowed(r1.intent, "add_to_cart")

    r2 = route_intent("Order dosa in Kolkata", profile={"city": "Bengaluru", "diet": "veg"})
    assert r2.intent == IntentType.CHANGE_LOCATION
    assert r2.entities.city == "Kolkata"
    assert r2.entities.city_supported is False


def test_unknown_intent_forbids_all_mutations():
    res = route_intent("blargle florp qux zzz", profile={"city": "Bengaluru", "diet": "veg"})
    assert res.intent == IntentType.UNKNOWN
    assert res.requires_clarification is True
    assert INTENT_TOOL_PERMISSIONS[res.intent] == frozenset()
    assert not is_tool_allowed(res.intent, "add_to_cart")
    assert not is_tool_allowed(res.intent, "place_order")
    assert not is_tool_allowed(res.intent, "cancel_order")


def test_conditional_yes_never_routes_to_confirm_order():
    r1 = route_intent("yes, but make it two", pending_confirmation=True)
    assert r1.intent != IntentType.CONFIRM_ORDER
    assert r1.intent == IntentType.UPDATE_QUANTITY
    assert r1.requires_confirmation is True

    r2 = route_intent("yes, without dairy", pending_confirmation=True)
    assert r2.intent != IntentType.CONFIRM_ORDER


def test_public_dict_shape():
    res = route_intent(
        "Place panipuri order",
        profile={"city": "Bengaluru", "diet": "veg"},
        cart_items=[{"id": "D1", "name": "Pani Puri (Special)"}],
    )
    d = res.to_public_dict()
    assert set(d.keys()) == {
        "intent", "confidence", "entities", "requires_clarification", "requires_confirmation"
    }
    assert d["intent"] == "PREVIEW_ORDER"
    assert isinstance(d["confidence"], float)
    assert set(d["entities"].keys()) == {"dish", "quantity", "budget", "city", "allergens", "order_id"}


def test_core_cart_and_search_intents():
    assert route_intent("hi").intent == IntentType.GREETING
    assert route_intent("Show my cart and total amount before placing the order.").intent == IntentType.VIEW_CART
    assert route_intent("clear cart").intent == IntentType.CLEAR_CART
    assert route_intent("Actually, change my budget to ₹250 and suggest something else.").intent == IntentType.CHANGE_BUDGET
    assert route_intent("something cheaper", recommendations=[{"id": "D1", "price": 200}]).intent == IntentType.REFINE_SEARCH
    assert route_intent("add the cheapest matching item to my cart", recommendations=[{"id": "D1", "price": 200}]).intent == IntentType.SELECT_RECOMMENDATION
    assert route_intent("remove dosa from cart", cart_items=[{"id": "D1", "name": "Masala Dosa"}]).intent == IntentType.REMOVE_FROM_CART
    assert route_intent("make it two", cart_items=[{"id": "D1", "name": "Masala Dosa"}]).intent == IntentType.UPDATE_QUANTITY
    assert route_intent("swap paneer for dosa", cart_items=[{"id": "D1", "name": "Kadai Paneer"}]).intent == IntentType.REPLACE_ITEM
    assert route_intent("I am allergic to sesame").intent == IntentType.ALLERGY_UPDATE
