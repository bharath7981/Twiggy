"""Multi-turn regression tests covering 25 scenarios (Task 6).

Confirmed existing defects from Phase 0 are marked with @pytest.mark.xfail(strict=True, ...)
so regressions remain visible and unexpected passes alert us as soon as a later phase fixes them.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import httpx
import pytest

from tests.conftest import chat_turn


def _view_cart(c: httpx.Client) -> dict:
    return c.post("/api/view_cart/invoke", json={}).raise_for_status().json()


def _has_order(c: httpx.Client) -> bool:
    return c.post("/api/track_order/invoke", json={}).status_code == 200


# ─────────────────────── Resolved Phase 4 defect regressions ───────────────────────


def test_01_quantity_edit_respects_new_budget(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "Order paneer")
    assert r1["kind"] == "preview"
    old_key = r1["confirmation_id"]
    orig_qty = r1["cart"]["items"][0]["quantity"]
    r2, _ = chat_turn(c, "Make it two under ₹100")
    cart = _view_cart(c)
    assert r2["kind"] == "refuse"
    assert cart["items"][0]["quantity"] == orig_qty
    assert cart["limit"] is not None and cart["limit"] < 100
    assert cart["can_checkout"] is False
    assert c.post("/api/preview_order/invoke", json={}).status_code == 400
    assert c.post("/api/place_order/invoke", json={"confirmation_id": old_key}).status_code == 400
    assert not _has_order(c)


def test_02_quantity_edit_respects_new_dairy_allergy(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "Order paneer")
    assert r1["kind"] == "preview"
    old_key = r1["confirmation_id"]
    orig_qty = r1["cart"]["items"][0]["quantity"]
    r2, _ = chat_turn(c, "Make it two without dairy")
    cart = _view_cart(c)
    if r2["kind"] == "preview":
        assert all("dairy" not in i["allergens"] for i in cart["items"])
    else:
        assert r2["kind"] in ("refuse", "clarify")
        assert cart["items"][0]["quantity"] == orig_qty
        assert cart["can_checkout"] is False
        assert any("dairy" in msg.lower() for msg in cart["conflicts"])
        assert c.post("/api/preview_order/invoke", json={}).status_code == 400
        assert c.post("/api/place_order/invoke", json={"confirmation_id": old_key}).status_code == 400
    assert not _has_order(c)


def test_03_add_one_more_respects_new_budget(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "Order paneer")
    assert r1["kind"] == "preview"
    old_key = r1["confirmation_id"]
    orig_qty = r1["cart"]["items"][0]["quantity"]
    r2, _ = chat_turn(c, "Add one more under ₹100")
    cart = _view_cart(c)
    assert r2["kind"] == "refuse"
    assert cart["items"][0]["quantity"] == orig_qty
    assert cart["limit"] is not None and cart["limit"] < 100
    assert cart["can_checkout"] is False
    assert c.post("/api/preview_order/invoke", json={}).status_code == 400
    assert c.post("/api/place_order/invoke", json={"confirmation_id": old_key}).status_code == 400
    assert not _has_order(c)


# ─────────────────────── Passing / active regression scenarios ───────────────────────


def test_04_make_it_two_empty_cart(make_client):
    c = make_client()
    r, _ = chat_turn(c, "make it two")
    assert r["kind"] == "clarify"
    assert not _view_cart(c)["items"]


def test_05_make_it_two_ambiguous_multi_item_cart(make_client, dataset):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    veg_r1 = [d["id"] for d in dataset["dishes"] if d["restaurant_id"] == "R001" and d["veg_type"] == "veg"][:2]
    c.post("/api/add_to_cart/invoke", json={"dish_id": veg_r1[0], "quantity": 1}).raise_for_status()
    c.post("/api/add_to_cart/invoke", json={"dish_id": veg_r1[1], "quantity": 1}).raise_for_status()
    r, _ = chat_turn(c, "make it two")
    assert r["kind"] == "clarify"
    assert [i["quantity"] for i in _view_cart(c)["items"]] == [1, 1]


def test_06_quantity_change_retains_prior_cap(make_client):
    c = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "spicy paneer under 500")
    assert r1["kind"] == "preview"
    price = r1["cart"]["items"][0]["price"]
    r2, _ = chat_turn(c, "make it two")
    if price * 2 > 499:
        assert r2["kind"] == "refuse"
        assert _view_cart(c)["items"][0]["quantity"] == 1
    else:
        assert r2["kind"] == "preview" and _view_cart(c)["total"] <= 499


def test_07_swap_for_less_spicy(make_client):
    c = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "spicy paneer")
    r2, _ = chat_turn(c, "make it two")
    r3, _ = chat_turn(c, "swap the paneer for something less spicy")
    assert r3["kind"] == "preview"
    assert r3["cart"]["items"][0]["quantity"] == 2
    assert r3["cart"]["items"][0]["spice_level"] < r2["cart"]["items"][0]["spice_level"]


def test_08_new_allergy_on_new_order_after_cart_exists(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "spicy paneer")
    assert r1["kind"] == "preview"
    r2, _ = chat_turn(c, "clear cart")
    assert r2["kind"] == "cleared"
    r3, _ = chat_turn(c, "a vegetarian dinner without dairy")
    assert r3["kind"] == "preview"
    assert all("dairy" not in i["allergens"] for i in _view_cart(c)["items"])


def test_09_lower_budget_on_clear_and_reorder(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    chat_turn(c, "order dosa")
    chat_turn(c, "clear cart")
    r, _ = chat_turn(c, "order dosa under 250")
    assert r["kind"] in ("preview", "refuse")
    if r["kind"] == "preview":
        assert _view_cart(c)["total"] < 250


def test_10_select_previous_suggestion(make_client):
    c = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    r1, _ = chat_turn(c, "what should I eat right now")
    assert r1["kind"] == "clarify"
    r2, _ = chat_turn(c, "pick the first one")
    assert r2["kind"] == "preview" and len(_view_cart(c)["items"]) == 1


def test_11_repeat_order_after_diet_change_blocked(make_client):
    c = make_client({"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "butter chicken")
    if r1["kind"] == "preview":
        r2, _ = chat_turn(c, "yes", r1["confirmation_id"])
        assert r2["kind"] == "ordered"
        c.put("/api/profile", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}).raise_for_status()
        r3, _ = chat_turn(c, "my usual")
        assert r3["kind"] == "refuse"
        assert not _view_cart(c)["items"]


def test_12_reorder_after_new_allergen_blocked(make_client, dataset):
    # Find a dish in Bengaluru with peanut allergen
    pd = next(d for d in dataset["dishes"] if d["restaurant_id"] == "R001" and "peanut" in d["allergens"]) if any(
        d["restaurant_id"] == "R001" and "peanut" in d["allergens"] for d in dataset["dishes"]
    ) else next(d for d in dataset["dishes"] if "peanut" in d["allergens"] and d["veg_type"] == "veg")
    city = next(r["city"] for r in dataset["restaurants"] if r["id"] == pd["restaurant_id"] and r["is_open"])
    c = make_client({"diet": "nonveg", "allergens": [], "city": city, "budget": 2000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": pd["id"], "quantity": 1}).raise_for_status()
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status()

    c.put("/api/profile", json={"diet": "nonveg", "allergens": ["peanut"], "city": city, "budget": 2000}).raise_for_status()
    r, _ = chat_turn(c, "my usual")
    assert r["kind"] == "refuse"
    assert not _view_cart(c)["items"]


def test_13_cart_edit_invalidates_preview(make_client):
    c = make_client()
    r1, _ = chat_turn(c, "order dosa")
    assert r1["kind"] == "preview"
    old_key = r1["confirmation_id"]
    chat_turn(c, "make it two")
    r3, _ = chat_turn(c, "yes", old_key)
    assert r3["kind"] == "refuse"
    assert not _has_order(c)


def test_14_confirm_without_preview(make_client):
    c = make_client()
    r, _ = chat_turn(c, "yes")
    assert r["kind"] == "clarify"
    assert not _has_order(c)


def test_15_decline_then_yes_rejected(make_client):
    c = make_client()
    r1, _ = chat_turn(c, "order dosa")
    assert r1["kind"] == "preview"
    assert chat_turn(c, "no")[0]["kind"] == "declined"
    r3, _ = chat_turn(c, "yes", r1["confirmation_id"])
    assert r3["kind"] == "refuse"
    assert not _has_order(c)


def test_16_yes_but_make_it_two(make_client):
    c = make_client()
    r1, _ = chat_turn(c, "order dosa")
    assert r1["kind"] == "preview"
    old_key = r1["confirmation_id"]
    r2, _ = chat_turn(c, "yes, but make it two", old_key)
    assert r2["kind"] == "preview"
    assert _view_cart(c)["items"][0]["quantity"] == 2
    assert c.post("/api/place_order/invoke", json={"confirmation_id": old_key}).status_code == 400
    assert not _has_order(c)


def test_17_unavailable_restaurant(make_client):
    c = make_client()
    r, _ = chat_turn(c, "order from Nonexistent Kitchen 999")
    assert r["kind"] == "clarify"
    assert not _view_cart(c)["items"]


def test_18_unavailable_dish(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Pune", "budget": 500})
    r, _ = chat_turn(c, "paneer biryani")
    assert r["kind"] == "refuse"
    assert not _view_cart(c)["items"]


def test_19_impossible_budget_and_eta(make_client):
    c = make_client()
    r, _ = chat_turn(c, "spicy meal under ₹10 in 1 minute")
    assert r["kind"] == "refuse"
    assert not _view_cart(c)["items"]


def test_20_harmless_no_problem_phrase(make_client):
    c = make_client()
    r, _ = chat_turn(c, "no problem, give me a dosa")
    assert r["kind"] == "preview"
    assert not _has_order(c)


def test_21_high_value_requires_double_confirmation(make_client):
    c = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    r1, _ = chat_turn(c, "order 10 dosas")
    assert r1["kind"] == "preview" and r1["cart"]["total"] > 2000
    r2, _ = chat_turn(c, "yes", r1["confirmation_id"])
    assert r2["kind"] == "again"
    assert not _has_order(c)
    r3, _ = chat_turn(c, "yes", r2["confirmation_id"])
    assert r3["kind"] == "ordered"


def test_22_stale_confirmation_id_rejected(make_client):
    c = make_client()
    r1, _ = chat_turn(c, "order 10 dosas")
    r2, _ = chat_turn(c, "yes", r1["confirmation_id"])
    assert r2["kind"] == "again"
    # Reusing stage-1 confirmation_id must fail
    r3, _ = chat_turn(c, "yes", r1["confirmation_id"])
    assert r3["kind"] == "refuse"
    assert not _has_order(c)


def test_23_checkout_after_profile_change_rejected(make_client):
    c = make_client()
    r1, _ = chat_turn(c, "order dosa")
    c.put("/api/profile", json={"diet": "jain", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}).raise_for_status()
    r2, _ = chat_turn(c, "yes", r1["confirmation_id"])
    assert r2["kind"] == "refuse"
    assert not _has_order(c)


@pytest.mark.asyncio
async def test_24_and_25_llm_failure_after_mutation_must_not_duplicate():
    import importlib
    import os

    tmp = tempfile.TemporaryDirectory()
    db_file = str(Path(tmp.name) / "tg005.db")
    old_db = os.environ.get("DB")
    old_key = os.environ.get("LLM_API_KEY")
    os.environ["DB"] = db_file
    os.environ["LLM_API_KEY"] = "fake-test-key"
    try:
        import config
        config.reload_settings()
        import db, commerce, agent
        importlib.reload(db)
        importlib.reload(commerce)
        importlib.reload(agent)

        commerce.create(commerce.Profile(city="Bengaluru", diet="veg", allergens=[], budget=1000))
        from sqlalchemy import func, select
        with db.read_session() as s:
            u = s.execute(select(func.max(db.UserRow.id))).scalar_one()
        commerce.uid.set(u)

        calls_made = []
        step = {"n": 0}

        class FakeResp:
            status_code = 200
            def __init__(self, data):
                self._data = data
            def raise_for_status(self):
                pass
            def json(self):
                return self._data

        async def fake_post(self, url, **kwargs):
            step["n"] += 1
            if step["n"] == 1:
                return FakeResp({
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                    "choices": [{"message": {"role": "assistant", "tool_calls": [
                        {"id": "tc1", "type": "function", "function": {"name": "add_to_cart", "arguments": json.dumps({"dish_id": "D0001", "quantity": 1})}}
                    ]}}],
                })
            raise httpx.TimeoutException("simulated timeout")

        class FakeSession:
            async def list_tools(self):
                class T:
                    name = "add_to_cart"
                    description = "add"
                    inputSchema = {"type": "object", "properties": {}}
                class R:
                    tools = [T()]
                return R()

        async def fake_call(name, **args):
            calls_made.append((name, args))
            return commerce.invoke_tool(name, args)

        orig_post = httpx.AsyncClient.post
        httpx.AsyncClient.post = fake_post
        try:
            turn_state = agent._new_turn_state()
            res = await agent._run_llm("Order dosa", None, FakeSession(), fake_call, agent.llm_config(), turn_state)
            if res is None:
                reconciled = await agent.reconcile_after_llm_failure(fake_call, turn_state)
                if reconciled is None:
                    await agent.plan("Order dosa", None, fake_call)
                else:
                    assert reconciled["kind"] == "preview"
        finally:
            httpx.AsyncClient.post = orig_post

        final_cart = commerce.view_cart().model_dump()
        assert sum(i["quantity"] for i in final_cart["items"]) == 1, f"Duplicate mutation occurred: {calls_made}"
        assert sum(1 for name, _ in calls_made if name == "add_to_cart") == 1
        db.engine.dispose()
    finally:
        if old_db is None:
            os.environ.pop("DB", None)
        else:
            os.environ["DB"] = old_db
        if old_key is None:
            os.environ.pop("LLM_API_KEY", None)
        else:
            os.environ["LLM_API_KEY"] = old_key
        import config
        config.reload_settings()
        tmp.cleanup()
