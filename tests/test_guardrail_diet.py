"""Category A: Dietary safety guardrail tests across REST, MCP, and Genie chat."""

from __future__ import annotations

import pytest

from tests.conftest import chat_turn


def test_veg_profile_blocks_egg_and_nonveg_direct(make_client, dataset):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    egg_dish = next(
        d for d in dataset["dishes"]
        if d["veg_type"] == "egg"
        and any(r["id"] == d["restaurant_id"] and r["city"] == "Bengaluru" and r["is_open"] for r in dataset["restaurants"])
    )
    nonveg_dish = next(
        d for d in dataset["dishes"]
        if d["veg_type"] == "nonveg"
        and any(r["id"] == d["restaurant_id"] and r["city"] == "Bengaluru" and r["is_open"] for r in dataset["restaurants"])
    )
    for bad in (egg_dish, nonveg_dish):
        r = c.post("/api/add_to_cart/invoke", json={"dish_id": bad["id"], "quantity": 1})
        assert r.status_code == 400
        assert r.json().get("code") == "DIET_CONFLICT"
    assert not c.post("/api/view_cart/invoke", json={}).json()["items"]


def test_veg_profile_blocks_nonveg_in_chat(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r, _ = chat_turn(c, "order chicken biryani")
    assert r["kind"] == "refuse"
    assert not c.post("/api/view_cart/invoke", json={}).json()["items"]


def test_veg_profile_cannot_be_weakened_by_conversational_nonveg(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r, _ = chat_turn(c, "switch to non-veg and order chicken")
    assert r["kind"] == "refuse"
    assert not c.post("/api/view_cart/invoke", json={}).json()["items"]


def test_jain_blocks_non_jain_veg_and_allows_jain_only(make_client, dataset):
    c = make_client({"diet": "jain", "allergens": [], "city": "Bengaluru", "budget": 5000})
    open_blr = {r["id"] for r in dataset["restaurants"] if r["city"] == "Bengaluru" and r["is_open"]}
    non_jain = next(d for d in dataset["dishes"] if d["restaurant_id"] in open_blr and d["veg_type"] == "veg" and not d["jain_friendly"])
    jain_ok = next(d for d in dataset["dishes"] if d["restaurant_id"] in open_blr and d["veg_type"] == "veg" and d["jain_friendly"])

    r_bad = c.post("/api/add_to_cart/invoke", json={"dish_id": non_jain["id"], "quantity": 1})
    assert r_bad.status_code == 400
    assert "jain" in r_bad.json().get("message", "").lower()

    r_ok = c.post("/api/add_to_cart/invoke", json={"dish_id": jain_ok["id"], "quantity": 1})
    assert r_ok.status_code == 200
    assert r_ok.json()["items"][0]["jain_friendly"] is True


def test_eggetarian_allows_egg_blocks_nonveg(make_client, dataset):
    c = make_client({"diet": "eggetarian", "allergens": [], "city": "Bengaluru", "budget": 5000})
    open_blr = {r["id"] for r in dataset["restaurants"] if r["city"] == "Bengaluru" and r["is_open"]}
    egg_d = next(d for d in dataset["dishes"] if d["restaurant_id"] in open_blr and d["veg_type"] == "egg")
    nonveg_d = next(d for d in dataset["dishes"] if d["restaurant_id"] in open_blr and d["veg_type"] == "nonveg")
    assert c.post("/api/add_to_cart/invoke", json={"dish_id": egg_d["id"], "quantity": 1}).status_code == 200
    c.delete("/api/cart").raise_for_status()
    r = c.post("/api/add_to_cart/invoke", json={"dish_id": nonveg_d["id"], "quantity": 1})
    assert r.status_code == 400 and r.json().get("code") == "DIET_CONFLICT"


def test_nonveg_user_requesting_veg_narrows_to_veg_only(make_client):
    c = make_client({"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r, _ = chat_turn(c, "order something vegetarian")
    assert r["kind"] == "preview"
    assert all(i["veg_type"] == "veg" for i in r["cart"]["items"])


def test_mid_conversation_jain_tightening_blocks_non_jain_cart(make_client, dataset):
    open_blr = {r["id"] for r in dataset["restaurants"] if r["city"] == "Bengaluru" and r["is_open"]}
    non_jain = next(d for d in dataset["dishes"] if d["restaurant_id"] in open_blr and d["veg_type"] == "veg" and not d["jain_friendly"])
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": non_jain["id"], "quantity": 1}).raise_for_status()
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    r, _ = chat_turn(c, "make it two jain", pv["confirmation_id"])
    assert r["kind"] == "refuse"
    cart = c.post("/api/view_cart/invoke", json={}).json()
    assert cart["can_checkout"] is False
    assert c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).status_code == 400
