"""Phase 13 regression tests: recommendation filtering, tie-breaking, variety & stale clearing."""

from __future__ import annotations

from genie.dishes import base_dish_name
from genie.recommendations import rank_recommendations, select_cheapest_item
from tests.conftest import chat_turn


def test_cheapest_tie_breaker_prefers_fastest_eta_then_highest_rating():
    cands = [
        {"id": "D3", "name": "Kadai Paneer", "price": 272, "eta_minutes": 28, "rating": 4.9},
        {"id": "D2", "name": "Kadai Paneer", "price": 272, "eta_minutes": 26, "rating": 4.5},
        {"id": "D1", "name": "Mysore Masala Dosa", "price": 272, "eta_minutes": 20, "rating": 4.4},
    ]
    pick = select_cheapest_item(cands)
    assert pick is not None
    assert pick["id"] == "D1"
    assert pick["name"] == "Mysore Masala Dosa"
    assert pick["eta_minutes"] == 20


def test_cheapest_tie_breaker_prefers_higher_rating_when_price_and_eta_match():
    cands = [
        {"id": "D1", "name": "Dish A", "price": 200, "eta_minutes": 20, "rating": 4.1},
        {"id": "D2", "name": "Dish B", "price": 200, "eta_minutes": 20, "rating": 4.8},
    ]
    assert select_cheapest_item(cands)["id"] == "D2"


def test_rank_recommendations_prefers_distinct_base_dishes():
    cands = [
        {"id": "D1", "name": "Pani Puri (Special)", "restaurant_id": "R1", "restaurant_name": "K1", "price": 92, "eta_minutes": 18, "rating": 4.9},
        {"id": "D2", "name": "Pani Puri (Large)", "restaurant_id": "R1", "restaurant_name": "K1", "price": 92, "eta_minutes": 18, "rating": 4.8},
        {"id": "D3", "name": "Pani Puri (Combo)", "restaurant_id": "R1", "restaurant_name": "K1", "price": 92, "eta_minutes": 18, "rating": 4.7},
        {"id": "D4", "name": "Masala Dosa", "restaurant_id": "R2", "restaurant_name": "K2", "price": 120, "eta_minutes": 22, "rating": 4.6},
        {"id": "D5", "name": "Pav Bhaji", "restaurant_id": "R1", "restaurant_name": "K1", "price": 138, "eta_minutes": 20, "rating": 4.5},
    ]
    picked = rank_recommendations(cands, profile={"budget": 500}, limit=3, prefer_variety=True)
    base_names = {base_dish_name(p["name"]) for p in picked}
    assert len(base_names) == 3


def test_rank_recommendations_excludes_rejected_ids():
    cands = [
        {"id": "D1", "name": "Masala Dosa", "restaurant_id": "R1", "restaurant_name": "K1", "price": 120, "eta_minutes": 18, "rating": 4.9},
        {"id": "D2", "name": "Idli Vada", "restaurant_id": "R1", "restaurant_name": "K1", "price": 100, "eta_minutes": 20, "rating": 4.7},
        {"id": "D3", "name": "Upma", "restaurant_id": "R1", "restaurant_name": "K1", "price": 90, "eta_minutes": 22, "rating": 4.6},
    ]
    picked = rank_recommendations(cands, profile={"budget": 500}, excluded_ids={"D1"}, limit=2)
    assert all(p["id"] != "D1" for p in picked)


def test_zero_match_search_clears_stale_recommendations(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    r1, _ = chat_turn(c, "Show me three vegetarian options")
    assert r1.get("recommendations")

    r2, _ = chat_turn(c, "Show me vegetarian food under ₹5")
    assert r2["kind"] == "refuse"
    assert not r2.get("recommendations")

    r3, e3 = chat_turn(c, "Add the first one")
    assert r3["kind"] != "preview"
    assert "add_to_cart" not in [e["tool"] for e in e3]


def test_something_else_excludes_previous_recommendations(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    r1, _ = chat_turn(c, "Suggest vegetarian food under ₹500")
    first_ids = {r["id"] for r in r1["recommendations"]}
    r2, _ = chat_turn(c, "No, something different")
    second_ids = {r["id"] for r in r2.get("recommendations", [])}
    assert second_ids
    assert not (first_ids & second_ids), f"Repeated recs: {first_ids & second_ids}"
