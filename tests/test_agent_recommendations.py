"""Content-grounded recommendation ranker and Hinglish multi-turn tests."""

from __future__ import annotations

from genie.intents import normalize_hinglish_turn
from genie.recommendations import rank_recommendations
from tests.conftest import chat_turn


def test_rank_recommendations_distinct_and_verified_labels():
    cands = [
        {"id": "D1", "name": "Spicy Paneer", "restaurant_id": "R1", "restaurant_name": "K1", "price": 250, "eta_minutes": 30, "rating": 4.6, "restaurant_rating": 4.5},
        {"id": "D2", "name": "Quick Dosa", "restaurant_id": "R2", "restaurant_name": "K2", "price": 180, "eta_minutes": 18, "rating": 4.4, "restaurant_rating": 4.3},
        {"id": "D3", "name": "Budget Idli", "restaurant_id": "R3", "restaurant_name": "K3", "price": 120, "eta_minutes": 24, "rating": 4.2, "restaurant_rating": 4.1},
    ]
    out = rank_recommendations(cands, profile={"budget": 300}, query_terms=["paneer"], limit=3)
    assert len(out) == 3
    assert out[0]["id"] == "D1" and "Best match" in out[0]["reason"]
    assert any("Faster delivery" in x["reason"] for x in out if x["id"] == "D2")
    assert any("Lower price" in x["reason"] for x in out if x["id"] == "D3")


def test_hinglish_normalization_and_multiturn_order(make_client):
    assert "under 300" in normalize_hinglish_turn("₹300 ke andar kuch teekha chahiye")
    assert "without peanut" in normalize_hinglish_turn("Peanuts nahi chahiye")
    assert "make it do" in normalize_hinglish_turn("Isko do kar do")
    assert "mild" in normalize_hinglish_turn("Thoda kam spicy dikhao")
    assert "swap paneer for dosa" in normalize_hinglish_turn("Paneer ki jagah dosa chahiye")

    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "₹400 ke andar kuch teekha veg chahiye, peanuts nahi")
    if r1["kind"] == "preview":
        assert r1["cart"]["total"] < 400
        assert all("peanut" not in i["allergens"] for i in r1["cart"]["items"])
        r2, _ = chat_turn(c, "Isko do kar do")
        if r2["kind"] == "preview":
            assert r2["cart"]["total"] < 400 and r2["cart"]["items"][0]["quantity"] == 2
        else:
            assert r2["kind"] == "refuse"
    else:
        assert r1["kind"] == "refuse"


def test_hinglish_conditional_approval_never_places_order(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "Order dosa")
    assert r1["kind"] == "preview"
    old_key = r1["confirmation_id"]
    r2, _ = chat_turn(c, "Haan, lekin dairy nahi chahiye", old_key)
    assert r2["kind"] != "ordered"
    assert c.post("/api/place_order/invoke", json={"confirmation_id": old_key}).status_code == 400
