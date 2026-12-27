"""MCP contract tests using the official Python MCP SDK over Streamable HTTP (Task 7)."""

from __future__ import annotations

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

REQUIRED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def test_mcp_rejects_missing_and_invalid_tokens(server_url: str):
    with httpx.Client(base_url=server_url, trust_env=False, timeout=10) as c:
        assert c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).status_code == 401
        assert c.post(
            "/mcp",
            headers={"Authorization": "Bearer invalid-token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        ).status_code == 401


@pytest.mark.asyncio
async def test_mcp_full_contract_and_isolation(server_url: str, make_client, dataset):
    a = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    b = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})

    async with httpx.AsyncClient(headers={"Authorization": a.headers["Authorization"]}, trust_env=False) as ha, \
        streamable_http_client(f"{server_url}/mcp", http_client=ha) as (ra, wa, _), \
        ClientSession(ra, wa) as sa, \
        httpx.AsyncClient(headers={"Authorization": b.headers["Authorization"]}, trust_env=False) as hb, \
        streamable_http_client(f"{server_url}/mcp", http_client=hb) as (rb, wb, _), \
        ClientSession(rb, wb) as sb:

        await sa.initialize()
        await sb.initialize()

        tools = (await sa.list_tools()).tools
        assert {t.name for t in tools} == REQUIRED_TOOLS
        assert all(t.inputSchema and t.outputSchema for t in tools)

        # Search & menu
        sr = await sa.call_tool("search_restaurants", {"veg": True, "max_price": 300, "max_eta": 30, "min_spice": 4})
        assert not sr.isError and sr.structuredContent["restaurants"]
        menu = await sa.call_tool("get_menu", {"restaurant_id": "R001"})
        assert not menu.isError and menu.structuredContent["id"] == "R001"

        # Closed restaurant blocked (R013 in Bengaluru)
        closed_dish = next(d["id"] for d in dataset["dishes"] if d["restaurant_id"] == "R013")
        r_closed = await sa.call_tool("add_to_cart", {"dish_id": closed_dish})
        assert r_closed.isError

        # Missing/empty/invalid confirmations rejected
        assert (await sa.call_tool("place_order", {"confirmation_id": ""})).isError
        assert (await sa.call_tool("place_order", {"confirmation_id": "invalid-key"})).isError

        # Add, view, preview, cross-user reject, place, replay reject, track, cancel
        assert not (await sa.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})).isError
        cart = await sa.call_tool("view_cart", {})
        assert not cart.isError and cart.structuredContent["total"] == 343
        assert not (await sb.call_tool("view_cart", {})).structuredContent["items"]

        pv = await sa.call_tool("preview_order", {})
        assert not pv.isError
        key = pv.structuredContent["confirmation_id"]
        assert key

        # Cross-user confirmation hijack rejected
        assert (await sb.call_tool("place_order", {"confirmation_id": key})).isError

        # Valid order succeeds
        placed = await sa.call_tool("place_order", {"confirmation_id": key})
        assert not placed.isError and placed.structuredContent["order"]["order_id"]
        oid = placed.structuredContent["order"]["order_id"]

        # Reused confirmation rejected
        assert (await sa.call_tool("place_order", {"confirmation_id": key})).isError

        # Track & cross-user track/cancel isolation
        tr = await sa.call_tool("track_order", {"order_id": oid})
        assert not tr.isError and tr.structuredContent["order_id"] == oid
        assert (await sb.call_tool("track_order", {"order_id": oid})).isError
        assert (await sb.call_tool("cancel_order", {"order_id": oid})).isError

        # Cancel eligible order
        cx = await sa.call_tool("cancel_order", {"order_id": oid})
        assert not cx.isError and cx.structuredContent["status"] == "CANCELLED"
