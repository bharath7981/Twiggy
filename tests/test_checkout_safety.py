"""Phase 13 regression tests: checkout safety, forbidden tools & cart context."""

from __future__ import annotations

from tests.conftest import chat_turn


def _view_cart(c):
    return c.post("/api/view_cart/invoke", json={}).raise_for_status().json()


def _place_panipuri_in_cart(c):
    # Find a valid Pani Puri in Bengaluru open kitchen (Urban Junction 109)
    res = c.post("/api/search_restaurants/invoke", json={"query": "Pani Puri"}).raise_for_status().json()
    dish = next(d for r in res["restaurants"] for d in r["dishes"] if "Pani Puri" in d["name"])
    c.post("/api/add_to_cart/invoke", json={"dish_id": dish["id"], "quantity": 1}).raise_for_status()
    return dish


def test_place_panipuri_order_does_not_search_or_add_pav_bhaji(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    dish = _place_panipuri_in_cart(c)
    before = _view_cart(c)
    assert len(before["items"]) == 1

    reply, events = chat_turn(c, "Place panipuri order")
    tools = [e["tool"] for e in events]
    assert "search_restaurants" not in tools
    assert "add_to_cart" not in tools
    assert "place_order" not in tools
    assert reply["kind"] == "preview"
    assert reply["confirmation_id"]
    after = _view_cart(c)
    assert len(after["items"]) == 1
    assert after["items"][0]["id"] == dish["id"]
    assert after["total"] == before["total"]
    assert "pav bhaji" not in reply["text"].lower()


def test_checkout_synonyms_never_call_search_or_add(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    dish = _place_panipuri_in_cart(c)
    for phrase in ("Order this", "Proceed with my order", "Checkout", "Place this order", "Confirm my food", "Book it", "Go ahead with this"):
        reply, events = chat_turn(c, phrase)
        tools = [e["tool"] for e in events]
        assert "search_restaurants" not in tools, f"{phrase} called search_restaurants"
        assert "add_to_cart" not in tools, f"{phrase} called add_to_cart"
        assert reply["kind"] == "preview"
        assert reply["cart"]["items"][0]["id"] == dish["id"]


def test_checkout_named_dish_not_in_cart_explains_mismatch(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    dish = _place_panipuri_in_cart(c)
    reply, events = chat_turn(c, "Place masala dosa order")
    tools = [e["tool"] for e in events]
    assert "add_to_cart" not in tools
    assert "search_restaurants" not in tools
    assert reply["kind"] == "clarify"
    assert "masala dosa" in reply["text"].lower()
    assert _view_cart(c)["items"][0]["id"] == dish["id"]


def test_checkout_multi_item_cart_single_dish_asks_clarification(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    res = c.post("/api/search_restaurants/invoke", json={"restaurant_id": "R109"}).raise_for_status().json()
    dishes = res["restaurants"][0]["dishes"]
    pp = next(d for d in dishes if "Pani Puri" in d["name"])
    pb = next(d for d in dishes if "Pav Bhaji" in d["name"])
    c.post("/api/add_to_cart/invoke", json={"dish_id": pp["id"], "quantity": 1}).raise_for_status()
    c.post("/api/add_to_cart/invoke", json={"dish_id": pb["id"], "quantity": 1}).raise_for_status()

    reply, events = chat_turn(c, "Place panipuri order")
    assert "add_to_cart" not in [e["tool"] for e in events]
    assert reply["kind"] == "clarify"
    assert len(_view_cart(c)["items"]) == 2


def test_empty_cart_checkout_and_view_cart_no_prior_order(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500})
    r1, e1 = chat_turn(c, "Checkout")
    assert r1["kind"] == "clarify"
    assert "empty" in r1["text"].lower()
    assert "add_to_cart" not in [e["tool"] for e in e1]

    r2, e2 = chat_turn(c, "Show my cart and total amount before placing the order.")
    assert "empty" in r2["text"].lower()
    assert "add_to_cart" not in [e["tool"] for e in e2]


def test_view_cart_after_order_placed_shows_order_context(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    dish = _place_panipuri_in_cart(c)
    pv, _ = chat_turn(c, "Place panipuri order")
    placed, _ = chat_turn(c, "Yes", pv["confirmation_id"])
    assert placed["kind"] == "ordered"

    vc, events = chat_turn(c, "Show my cart and total amount before placing the order.")
    assert "empty" in vc["text"].lower()
    assert "placed" in vc["text"].lower()
    assert str(dish["price"]) in vc["text"]
    assert "add_to_cart" not in [e["tool"] for e in events]


def test_expired_and_changed_cart_confirmations_rejected(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 1000})
    dish = _place_panipuri_in_cart(c)
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    key = pv["confirmation_id"]
    # Mutate cart -> invalidates confirmation
    c.post("/api/add_to_cart/invoke", json={"dish_id": dish["id"], "quantity": 2, "mode": "set"}).raise_for_status()
    assert c.post("/api/place_order/invoke", json={"confirmation_id": key}).status_code == 400
    assert c.post("/api/place_order/invoke", json={"confirmation_id": "invalid-fake-token"}).status_code == 400


def test_repeated_yes_after_order_placed_does_not_double_order(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    _place_panipuri_in_cart(c)
    pv, _ = chat_turn(c, "Checkout")
    placed, _ = chat_turn(c, "Yes", pv["confirmation_id"])
    assert placed["kind"] == "ordered"
    second, events = chat_turn(c, "Yes", pv["confirmation_id"])
    assert "place_order" not in [e["tool"] for e in events] or second["kind"] != "ordered"
    # Verify only 1 order exists
    orders = c.get("/api/orders").raise_for_status().json()["orders"]
    assert len(orders) == 1
    assert second["kind"] in ("refuse", "status", "clarify")


def test_unknown_dish_and_gibberish_never_mutate_cart(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": 500})
    r1, e1 = chat_turn(c, "blorp zingaloo qux")
    assert "add_to_cart" not in [e["tool"] for e in e1]
    assert _view_cart(c)["items"] == []
    assert r1["kind"] in ("clarify", "refuse")

    r2, e2 = chat_turn(c, "order kryptonite pizza")
    assert "add_to_cart" not in [e["tool"] for e in e2]
    assert _view_cart(c)["items"] == []
