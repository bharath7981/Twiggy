"""Profile management & validation tests (Phase 2)."""

from __future__ import annotations

import pytest


def test_profile_retrieve_and_update_all_fields(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
    initial = c.get("/api/profile").raise_for_status().json()
    assert initial["city"] == "Bengaluru" and initial["diet"] == "veg"

    updated_payload = {
        "city": "Hyderabad",
        "address": "Madhapur, Hyderabad",
        "diet": "jain",
        "allergens": [" Groundnut ", "PEANUTS", "Milk", "Dairy", "Cashew", "Prawn", "Wheat", "Soya"],
        "budget": 850,
        "lat": 17.4483,
        "lng": 78.3915,
    }
    res = c.put("/api/profile", json=updated_payload).raise_for_status().json()
    assert res["city"] == "Hyderabad"
    assert res["address"] == "Madhapur, Hyderabad"
    assert res["diet"] == "jain"
    assert res["budget"] == 850
    assert res["lat"] == 17.4483 and res["lng"] == 78.3915
    assert res["allergens"] == ["dairy", "gluten", "peanut", "shellfish", "soy", "tree_nut"]

    re_read = c.get("/api/profile").raise_for_status().json()
    assert re_read == res


@pytest.mark.parametrize(
    "bad_override",
    [
        {"city": "Kolkata"},
        {"diet": "vegan"},
        {"address": ""},
        {"budget": 0},
        {"budget": -100},
        {"lat": 17.44, "lng": None},
        {"lat": None, "lng": 78.39},
        {"lat": 95.0, "lng": 78.39},
        {"lat": 17.44, "lng": 200.0},
        {"allergens": ["sesame"]},
    ],
)
def test_profile_rejects_invalid_fields(make_client, bad_override: dict):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
    payload = {"city": "Bengaluru", "address": "MG Road", "diet": "veg", "allergens": [], "budget": 500}
    payload.update(bad_override)
    assert c.put("/api/profile", json=payload).status_code == 422
