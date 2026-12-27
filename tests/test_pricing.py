"""Pricing engine & budget boundary tests (Category E)."""

from __future__ import annotations


def test_line_total_cart_total_and_explicit_budget_caps(make_client, dataset):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    veg_r1 = [d for d in dataset["dishes"] if d["restaurant_id"] == "R001" and d["veg_type"] == "veg"][:2]
    d1, d2 = veg_r1[0], veg_r1[1]

    cart1 = c.post("/api/cart/items", json={"dish_id": d1["id"], "quantity": 2}).raise_for_status().json()
    assert cart1["items"][0]["line_total"] == d1["price"] * 2
    assert cart1["total"] == d1["price"] * 2

    # Adding d2 with exact inclusive cap succeeds
    exact_cap = d1["price"] * 2 + d2["price"]
    cart2 = c.post("/api/cart/items", json={"dish_id": d2["id"], "quantity": 1, "max_total": exact_cap}).raise_for_status().json()
    assert cart2["total"] == exact_cap

    # Increasing quantity past cap fails with BUDGET_EXCEEDED and preserves cart
    over = c.patch(f"/api/cart/items/{d2['id']}", json={"quantity": 2, "max_total": exact_cap})
    assert over.status_code == 400 and over.json()["code"] == "BUDGET_EXCEEDED"
    assert c.get("/api/cart").json()["total"] == exact_cap


def test_exact_2000_single_confirm_and_above_2000_double(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 10000})
    # D1354 = Fruit Custard (₹100): 20 * 100 == ₹2,000 exact -> single confirm
    c.post("/api/cart/items", json={"dish_id": "D1354", "quantity": 20}).raise_for_status()
    pv = c.post("/api/orders/preview").raise_for_status().json()
    assert pv["total"] == 2000 and pv["requires_second_confirmation"] is False

    # 21 * 100 == ₹2,100 > ₹2,000 -> double confirm
    c.patch("/api/cart/items/D1354", json={"quantity": 21}).raise_for_status()
    pv2 = c.post("/api/orders/preview").raise_for_status().json()
    assert pv2["total"] == 2100 and pv2["requires_second_confirmation"] is True
    first = c.post("/api/orders", json={"confirmation_id": pv2["confirmation_id"]}).raise_for_status().json()
    assert first["requires_second_confirmation"] is True and first["order"] is None
    second = c.post("/api/orders", json={"confirmation_id": first["confirmation_id"]}).raise_for_status().json()
    assert second["order"]["total"] == 2100
