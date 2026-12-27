"""Menu retrieval tests (Category B)."""

from __future__ import annotations


def test_menu_valid_closed_unknown_wrong_city_and_rest_alias(make_client):
    c = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    menu = c.get("/api/restaurants/R001/menu").raise_for_status().json()
    assert menu["id"] == "R001" and menu["availability_note"] is None
    assert "description" not in menu
    assert all(d["veg_type"] == "veg" and "peanut" not in d["allergens"] and d["line_total"] == d["price"] for d in menu["dishes"])

    # Closed restaurant R013 clearly marked unavailable
    closed_menu = c.get("/api/restaurants/R013/menu").raise_for_status().json()
    assert closed_menu["is_open"] is False
    assert closed_menu["availability_note"] is not None

    # Unknown ID
    r_unk = c.get("/api/restaurants/R999/menu")
    assert r_unk.status_code == 400 and r_unk.json()["code"] == "RESTAURANT_NOT_FOUND"

    # Wrong city (R026 is Mumbai)
    r_city = c.get("/api/restaurants/R026/menu")
    assert r_city.status_code == 400 and r_city.json()["code"] == "OUTSIDE_DELIVERY_AREA"
