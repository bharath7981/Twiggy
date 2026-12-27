"""Delivery ETA & Haversine distance engine tests (Category C)."""

from __future__ import annotations

import math

import commerce


def test_haversine_zero_and_known_distance():
    assert commerce.haversine_km(12.9716, 77.5946, 12.9716, 77.5946) == 0.0
    assert commerce.travel_minutes_for_km(0.0) == 0
    # 4 km at 20 km/h == 12 min
    assert commerce.travel_minutes_for_km(4.0, speed_kmph=20.0) == 12
    # Approximate Bengaluru -> Hyderabad (~500 km)
    km = commerce.haversine_km(12.9716, 77.5946, 17.385, 78.4867)
    assert 480 < km < 520


def test_eta_consistency_multi_item_and_address_change(make_client, dataset):
    r1 = next(r for r in dataset["restaurants"] if r["id"] == "R001")
    # Place user right at restaurant coords => travel == 0 => eta == prep_minutes
    c = make_client(
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000, "lat": r1["lat"], "lng": r1["lng"]}
    )
    mn = c.get("/api/restaurants/R001/menu").raise_for_status().json()
    d_map = {d["id"]: d for d in mn["dishes"]}
    assert all(d["eta_minutes"] == d["prep_minutes"] for d in mn["dishes"])

    # Two dishes from R001 -> cart ETA = max(prep_minutes) + 0
    picked = sorted(mn["dishes"], key=lambda x: x["prep_minutes"])
    d_fast, d_slow = picked[0], picked[-1]
    c.post("/api/cart/items", json={"dish_id": d_fast["id"], "quantity": 1}).raise_for_status()
    cart = c.post("/api/cart/items", json={"dish_id": d_slow["id"], "quantity": 1}).raise_for_status().json()
    assert cart["eta_minutes"] == d_slow["eta_minutes"]

    # Consistent across search, cart, preview & placed order
    pv = c.post("/api/orders/preview").raise_for_status().json()
    assert pv["eta_minutes"] == cart["eta_minutes"]
    order = c.post("/api/orders", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status().json()["order"]
    assert order["eta_minutes"] == cart["eta_minutes"]

    # Fallback coords change ETA when user moves away
    c.put("/api/profile", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000}).raise_for_status()
    mn_center = c.get("/api/restaurants/R001/menu").raise_for_status().json()
    d_center = next(d for d in mn_center["dishes"] if d["id"] == d_fast["id"])
    assert d_center["eta_minutes"] >= d_map[d_fast["id"]]["eta_minutes"]
