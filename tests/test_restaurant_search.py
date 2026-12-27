"""Restaurant search & combined filtering tests (Category A)."""

from __future__ import annotations


def test_search_city_cuisine_veg_jain_egg_and_allergens(make_client):
    # Veg user requesting veg + spice>=4 + price<=300 + eta<=30 + no peanut
    c_veg = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    r = c_veg.post(
        "/api/search_restaurants/invoke",
        json={"veg": True, "max_price": 300, "max_eta": 30, "min_spice": 4, "exclude_allergens": ["peanut"]},
    ).raise_for_status().json()
    assert r["restaurants"]
    for rest in r["restaurants"]:
        assert rest["city"] == "Bengaluru" and rest["is_open"] is True
        for d in rest["dishes"]:
            assert d["veg_type"] == "veg"
            assert d["price"] <= 300
            assert d["eta_minutes"] <= 30
            assert 4 <= d["spice_level"] <= 5
            assert "peanut" not in d["allergens"]

    # Cross-city filter returns empty without loosening active delivery city
    r_other = c_veg.post("/api/search_restaurants/invoke", json={"city": "Mumbai"}).raise_for_status().json()
    assert r_other["restaurants"] == []

    # Jain filter requires jain_friendly=True
    c_jain = make_client({"diet": "jain", "allergens": ["gluten"], "city": "Delhi", "budget": 500})
    r_j = c_jain.post("/api/search_restaurants/invoke", json={"max_price": 400}).raise_for_status().json()
    assert r_j["restaurants"]
    for rest in r_j["restaurants"]:
        for d in rest["dishes"]:
            assert d["veg_type"] == "veg" and d["jain_friendly"] is True and "gluten" not in d["allergens"] and d["price"] <= 400

    # Eggetarian allows veg & egg, blocks nonveg, enforces dairy allergy + rating
    c_egg = make_client({"diet": "eggetarian", "allergens": ["dairy"], "city": "Bengaluru", "budget": 500})
    r_e = c_egg.post("/api/search_restaurants/invoke", json={"min_rating": 4.0}).raise_for_status().json()
    for rest in r_e["restaurants"]:
        assert rest["rating"] >= 4.0
        for d in rest["dishes"]:
            assert d["veg_type"] in ("veg", "egg") and "dairy" not in d["allergens"]


def test_search_query_plurals_ranking_closed_exclusion_and_invalid_filters(make_client):
    c = make_client({"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    # Case-insensitive & plural normalization
    r1 = c.post("/api/search_restaurants/invoke", json={"query": "MASALA DOSAS"}).raise_for_status().json()
    r2 = c.post("/api/search_restaurants/invoke", json={"query": "masala dosa"}).raise_for_status().json()
    assert r1 == r2 and r1["restaurants"]  # deterministic ranking

    # Closed restaurant R013 never appears in search results
    r_closed = c.post("/api/search_restaurants/invoke", json={"restaurant_id": "R013"}).raise_for_status().json()
    assert r_closed["restaurants"] == []

    # Contradictory spice range & negative price/eta rejected with structured error codes
    bad_spice = c.post("/api/search_restaurants/invoke", json={"min_spice": 5, "max_spice": 2})
    assert bad_spice.status_code == 400 and bad_spice.json()["code"] == "INVALID_FILTER"
    bad_price = c.post("/api/search_restaurants/invoke", json={"max_price": -10})
    assert bad_price.status_code == 400 and bad_price.json()["code"] == "INVALID_FILTER"
    bad_eta = c.post("/api/search_restaurants/invoke", json={"max_eta": -5})
    assert bad_eta.status_code == 400 and bad_eta.json()["code"] == "INVALID_FILTER"
