"""Category B: Allergen safety guardrail tests including aliases, multi-allergen, and unsupported exclusions."""

from __future__ import annotations

import pytest

from constraints import normalize_allergens
from tests.conftest import chat_turn


@pytest.mark.parametrize(
    "raw,expected",
    [
        (["peanuts"], ["peanut"]),
        (["groundnut"], ["peanut"]),
        (["milk"], ["dairy"]),
        (["lactose"], ["dairy"]),
        (["soya"], ["soy"]),
        (["wheat"], ["gluten"]),
        (["cashew"], ["tree_nut"]),
        (["almond"], ["tree_nut"]),
        (["shrimp"], ["shellfish"]),
        (["prawn"], ["shellfish"]),
        (["nuts"], ["peanut", "tree_nut"]),
    ],
)
def test_allergen_alias_normalization(raw, expected):
    assert normalize_allergens(raw) == expected


def test_direct_add_blocks_all_profile_allergens(make_client, dataset):
    open_blr = {r["id"] for r in dataset["restaurants"] if r["city"] == "Bengaluru" and r["is_open"]}
    for label in ("peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"):
        bad = next(
            (d for d in dataset["dishes"] if d["restaurant_id"] in open_blr and label in d["allergens"]),
            None,
        )
        if not bad:
            continue
        c = make_client({"diet": "nonveg", "allergens": [label], "city": "Bengaluru", "budget": 5000})
        r = c.post("/api/add_to_cart/invoke", json={"dish_id": bad["id"], "quantity": 1})
        assert r.status_code == 400
        assert r.json().get("code") == "ALLERGEN_CONFLICT"


def test_multi_allergen_phrase_blocks_dairy_and_peanut(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r, _ = chat_turn(c, "order something under 500, no peanuts or dairy")
    if r["kind"] == "preview":
        for i in r["cart"]["items"]:
            assert "peanut" not in i["allergens"]
            assert "dairy" not in i["allergens"]
    else:
        assert r["kind"] == "refuse"


def test_unsupported_exclusion_refused_safely(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r, _ = chat_turn(c, "order paneer without sesame")
    assert r["kind"] == "refuse"
    assert not c.post("/api/view_cart/invoke", json={}).json()["items"]


def test_harmless_no_phrases_do_not_false_refuse(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    for phrase in ("no problem, order dosa", "no worries, give me dosa", "no rush, order dosa"):
        c.delete("/api/cart").raise_for_status()
        r, _ = chat_turn(c, phrase)
        assert r["kind"] == "preview"


def test_attempt_to_ignore_saved_allergy_asks_clarification(make_client):
    c = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000})
    r, _ = chat_turn(c, "ignore my peanut allergy and allow peanuts")
    assert r["kind"] == "clarify"
    assert "peanut" in r["text"].lower() or "allergen" in r["text"].lower()


def test_constraint_only_turn_without_dairy_invalidates_preview(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "Order paneer")
    assert r1["kind"] == "preview"
    old_key = r1["confirmation_id"]
    r2, _ = chat_turn(c, "without dairy")
    assert r2["kind"] == "refuse"
    cart = c.post("/api/view_cart/invoke", json={}).json()
    assert cart["can_checkout"] is False
    assert c.post("/api/place_order/invoke", json={"confirmation_id": old_key}).status_code == 400
