"""End-to-end commerce integration journeys via REST & MCP (Task 23)."""

from __future__ import annotations

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@pytest.mark.asyncio
async def test_e2e_veg_search_cart_replace_order_track_cancel_via_mcp(server_url: str, make_client):
    c = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000})
    async with httpx.AsyncClient(headers={"Authorization": c.headers["Authorization"]}, trust_env=False) as h, \
        streamable_http_client(f"{server_url}/mcp", http_client=h) as (r, w, _), \
        ClientSession(r, w) as session:
        await session.initialize()

        # Combined filters: spicy >=4, veg, no peanuts, <=300, <=30 min
        sr = await session.call_tool(
            "search_restaurants",
            {"veg": True, "min_spice": 4, "max_price": 300, "max_eta": 30, "exclude_allergens": ["peanut"]},
        )
        assert not sr.isError and sr.structuredContent["restaurants"]
        rest = sr.structuredContent["restaurants"][0]
        dish1 = rest["dishes"][0]

        # Retrieve menu and pick second dish for replacement
        mn = await session.call_tool("get_menu", {"restaurant_id": rest["id"]})
        assert not mn.isError
        dish2 = next(d for d in mn.structuredContent["dishes"] if d["id"] != dish1["id"])

        # Add, replace preserving quantity, preview, confirm, track, cancel
        await session.call_tool("add_to_cart", {"dish_id": dish1["id"], "quantity": 2})
        rep = await session.call_tool("add_to_cart", {"dish_id": dish2["id"], "replace_id": dish1["id"], "quantity": 2})
        assert not rep.isError
        cart = rep.structuredContent
        assert cart["items"][0]["id"] == dish2["id"] and cart["items"][0]["quantity"] == 2
        assert cart["total"] == dish2["price"] * 2

        pv = await session.call_tool("preview_order", {})
        assert not pv.isError
        key = pv.structuredContent["confirmation_id"]
        placed = await session.call_tool("place_order", {"confirmation_id": key})
        if placed.structuredContent["requires_second_confirmation"]:
            placed = await session.call_tool("place_order", {"confirmation_id": placed.structuredContent["confirmation_id"]})
        order = placed.structuredContent["order"]
        assert order["total"] == dish2["price"] * 2

        tr = await session.call_tool("track_order", {"order_id": order["order_id"]})
        assert tr.structuredContent["status"] == "PLACED"
        cx = await session.call_tool("cancel_order", {"order_id": order["order_id"]})
        assert cx.structuredContent["status"] == "CANCELLED"
        # Subsequent tracking stays CANCELLED
        assert (await session.call_tool("track_order", {"order_id": order["order_id"]})).structuredContent["status"] == "CANCELLED"


def test_e2e_rest_aliases_and_independent_users(make_client):
    a = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    b = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})

    a.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    b.post("/api/cart/items", json={"dish_id": "D1354", "quantity": 2}).raise_for_status()

    pv_a = a.post("/api/orders/preview").raise_for_status().json()
    pv_b = b.post("/api/orders/preview").raise_for_status().json()

    oa = a.post("/api/orders", json={"confirmation_id": pv_a["confirmation_id"]}).raise_for_status().json()["order"]
    ob = b.post("/api/orders", json={"confirmation_id": pv_b["confirmation_id"]}).raise_for_status().json()["order"]

    assert oa["total"] == 343 and ob["total"] == 200
    assert a.get(f"/api/orders/{oa['order_id']}").json()["order_id"] == oa["order_id"]
    assert b.get(f"/api/orders/{oa['order_id']}").status_code == 400
    assert a.post(f"/api/orders/{oa['order_id']}/cancel").json()["status"] == "CANCELLED"
