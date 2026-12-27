"""Profile change & cart consistency tests (Phase 2 Task 11)."""

from __future__ import annotations


def test_preserve_cart_diet_conflict_blocks_checkout_and_allows_recovery(make_client, dataset):
    nonveg = next(
        d for d in dataset["dishes"] if d["restaurant_id"] == "R001" and d["veg_type"] == "nonveg"
    ) if any(d["restaurant_id"] == "R001" and d["veg_type"] == "nonveg" for d in dataset["dishes"]) else next(
        d for d in dataset["dishes"] if d["veg_type"] == "nonveg" and any(r["id"] == d["restaurant_id"] and r["is_open"] for r in dataset["restaurants"])
    )
    city = next(r["city"] for r in dataset["restaurants"] if r["id"] == nonveg["restaurant_id"])
    c = make_client({"diet": "nonveg", "allergens": [], "city": city, "budget": 1000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": nonveg["id"], "quantity": 1}).raise_for_status()
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()

    # Change diet to veg while preserving cart for recovery
    c.put(
        "/api/profile?preserve_cart=true",
        json={"diet": "veg", "allergens": [], "city": city, "budget": 1000},
    ).raise_for_status()

    # Cart remains viewable with explicit conflict & can_checkout=False
    cart = c.post("/api/view_cart/invoke", json={}).raise_for_status().json()
    assert len(cart["items"]) == 1
    assert cart["can_checkout"] is False
    assert any("diet conflict" in msg.lower() for msg in cart["conflicts"])

    # Checkout strictly blocked
    assert c.post("/api/preview_order/invoke", json={}).status_code == 400
    assert c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).status_code == 400

    # Recovery via remove works cleanly
    recovered = c.post("/api/add_to_cart/invoke", json={"dish_id": nonveg["id"], "quantity": 0, "mode": "set"}).raise_for_status().json()
    assert recovered["items"] == [] and recovered["conflicts"] == []


def test_preserve_cart_allergen_and_city_conflicts(make_client, dataset):
    dairy_dish = next(
        d for d in dataset["dishes"] if "dairy" in d["allergens"] and d["veg_type"] == "veg"
        and any(r["id"] == d["restaurant_id"] and r["is_open"] and r["city"] == "Bengaluru" for r in dataset["restaurants"])
    )
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": dairy_dish["id"], "quantity": 1}).raise_for_status()

    # Declare dairy allergy
    c.put("/api/profile?preserve_cart=true", json={"diet": "veg", "allergens": ["dairy"], "city": "Bengaluru", "budget": 1000}).raise_for_status()
    cart1 = c.post("/api/view_cart/invoke", json={}).json()
    assert cart1["can_checkout"] is False and any("dairy" in m.lower() for m in cart1["conflicts"])
    assert c.post("/api/preview_order/invoke", json={}).status_code == 400

    # Change city to Hyderabad
    c.put("/api/profile?preserve_cart=true", json={"diet": "veg", "allergens": [], "city": "Hyderabad", "budget": 1000}).raise_for_status()
    cart2 = c.post("/api/view_cart/invoke", json={}).json()
    assert cart2["can_checkout"] is False and any("outside your city" in m.lower() for m in cart2["conflicts"])
    assert c.post("/api/preview_order/invoke", json={}).status_code == 400


def test_budget_reduction_and_address_change_invalidate_preview_and_preserve_history(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000, "address": "Old Address 1"})
    c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    pv1 = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    o = c.post("/api/place_order/invoke", json={"confirmation_id": pv1["confirmation_id"]}).raise_for_status().json()["order"]
    assert o["address"] == "Old Address 1"

    # Add again, preview, then reduce budget below total (₹343 > ₹200)
    c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    pv2 = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    c.put("/api/profile?preserve_cart=true", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 200, "address": "New Address 2"}).raise_for_status()

    # Old preview invalidated; new preview requires second confirmation
    assert c.post("/api/place_order/invoke", json={"confirmation_id": pv2["confirmation_id"]}).status_code == 400
    pv3 = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    assert pv3["requires_second_confirmation"] is True and pv3["over_budget"] is True

    # Historical order keeps Old Address 1
    hist = c.post("/api/track_order/invoke", json={"order_id": o["order_id"]}).raise_for_status().json()
    assert hist["address"] == "Old Address 1"
