"""Cart management & business rule tests (Category D)."""

from __future__ import annotations


def test_cart_add_increment_set_replace_remove_clear(make_client, dataset):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    veg_r1 = [d for d in dataset["dishes"] if d["restaurant_id"] == "R001" and d["veg_type"] == "veg"][:2]
    d1, d2 = veg_r1[0], veg_r1[1]

    # Add & increment
    c.post("/api/cart/items", json={"dish_id": d1["id"], "quantity": 1}).raise_for_status()
    cart = c.post("/api/cart/items", json={"dish_id": d1["id"], "quantity": 2, "mode": "add"}).raise_for_status().json()
    assert cart["items"][0]["quantity"] == 3

    # Set exact quantity
    cart = c.patch(f"/api/cart/items/{d1['id']}", json={"quantity": 2}).raise_for_status().json()
    assert cart["items"][0]["quantity"] == 2

    # Atomic replace preserves quantity
    cart = c.post("/api/cart/items", json={"dish_id": d2["id"], "replace_id": d1["id"], "quantity": 2}).raise_for_status().json()
    assert len(cart["items"]) == 1 and cart["items"][0]["id"] == d2["id"] and cart["items"][0]["quantity"] == 2

    # Failed replacement (unknown dish) rolls back & preserves original cart
    bad_rep = c.post("/api/cart/items", json={"dish_id": "D9999", "replace_id": d2["id"], "quantity": 1})
    assert bad_rep.status_code == 400 and bad_rep.json()["code"] == "DISH_NOT_FOUND"
    assert c.get("/api/cart").json()["items"][0]["id"] == d2["id"]

    # Remove single item via DELETE
    cart = c.delete(f"/api/cart/items/{d2['id']}").raise_for_status().json()
    assert cart["items"] == [] and cart["total"] == 0

    # Atomic clear
    c.post("/api/cart/items", json={"dish_id": d1["id"], "quantity": 1}).raise_for_status()
    c.post("/api/cart/items", json={"dish_id": d2["id"], "quantity": 1}).raise_for_status()
    pv = c.post("/api/orders/preview").raise_for_status().json()
    cleared = c.delete("/api/cart").raise_for_status().json()
    assert cleared["items"] == [] and cleared["can_checkout"] is False
    # Clearing invalidates pending confirmation
    assert c.post("/api/orders", json={"confirmation_id": pv["confirmation_id"]}).status_code == 400


def test_cart_rejects_invalid_qty_closed_wrong_rest_diet_and_allergens(make_client, dataset):
    c = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 5000})

    # Unknown dish, negative qty, 0 with add mode, >100 qty
    assert c.post("/api/cart/items", json={"dish_id": "D9999"}).json()["code"] == "DISH_NOT_FOUND"
    assert c.post("/api/cart/items", json={"dish_id": "D0001", "quantity": -1}).json()["code"] == "INVALID_QUANTITY"
    assert c.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 0, "mode": "add"}).json()["code"] == "INVALID_QUANTITY"
    assert c.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 101}).json()["code"] == "QUANTITY_LIMIT_EXCEEDED"

    # Closed restaurant R013
    closed_d = next(d["id"] for d in dataset["dishes"] if d["restaurant_id"] == "R013")
    r_cl = c.post("/api/cart/items", json={"dish_id": closed_d})
    assert r_cl.status_code == 400 and r_cl.json()["code"] == "RESTAURANT_CLOSED"

    # Multiple restaurants blocked while preserving existing cart
    c.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    other_r_dish = next(
        d["id"] for d in dataset["dishes"]
        if d["restaurant_id"] != "R001" and d["veg_type"] == "veg" and "peanut" not in d["allergens"]
        and any(r["id"] == d["restaurant_id"] and r["city"] == "Bengaluru" and r["is_open"] for r in dataset["restaurants"])
    )
    r_mr = c.post("/api/cart/items", json={"dish_id": other_r_dish})
    assert r_mr.status_code == 400 and r_mr.json()["code"] == "MULTIPLE_RESTAURANTS"
    assert len(c.get("/api/cart").json()["items"]) == 1

    # Incompatible replacement from closed/nonveg rolls back cleanly
    nonveg_d = next(
        d["id"] for d in dataset["dishes"]
        if d["veg_type"] == "nonveg"
        and any(r["id"] == d["restaurant_id"] and r["city"] == "Bengaluru" and r["is_open"] for r in dataset["restaurants"])
    )
    r_nv = c.post("/api/cart/items", json={"dish_id": nonveg_d, "replace_id": "D0001"})
    assert r_nv.status_code == 400 and r_nv.json()["code"] == "DIET_CONFLICT"
    assert c.get("/api/cart").json()["items"][0]["id"] == "D0001"

    # Empty cart preview rejected
    c.delete("/api/cart").raise_for_status()
    r_ep = c.post("/api/orders/preview")
    assert r_ep.status_code == 400 and r_ep.json()["code"] == "EMPTY_CART"
