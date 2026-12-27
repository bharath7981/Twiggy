"""Category I: Genie <-> External MCP client interoperability & 3-user isolation."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from tests.conftest import chat_turn


@pytest.mark.asyncio
async def test_genie_and_external_mcp_share_cart_and_invalidate_preview(server_url: str, make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 2000})
    r1, tools1 = chat_turn(c, "Order dosa")
    assert r1["kind"] == "preview"
    assert any(t["tool"] == "add_to_cart" for t in tools1)
    old_key = r1["confirmation_id"]
    dish_id = r1["cart"]["items"][0]["id"]

    # External MCP client reads Genie's cart and modifies quantity
    async with httpx.AsyncClient(headers={"Authorization": c.headers["Authorization"]}, trust_env=False) as hc, \
        streamable_http_client(f"{server_url}/mcp", http_client=hc) as (r, w, _), \
        ClientSession(r, w) as s:
        await s.initialize()
        vc = await s.call_tool("view_cart", {})
        assert vc.structuredContent["items"][0]["id"] == dish_id
        assert vc.structuredContent["items"][0]["quantity"] == 1
        upd = await s.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": 2, "mode": "set"})
        assert not upd.isError and upd.structuredContent["items"][0]["quantity"] == 2

    # Old Genie confirmation is now INVALIDATED
    r2, _ = chat_turn(c, "yes", old_key)
    assert r2["kind"] == "refuse"
    # Fresh Genie preview reflects qty=2 from external MCP edit
    r3, _ = chat_turn(c, "preview")
    assert r3["kind"] == "preview"
    assert r3["cart"]["items"][0]["quantity"] == 2


@pytest.mark.asyncio
async def test_three_independent_users_interleaved_mcp_isolation(server_url: str, make_client):
    ua = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    ub = make_client({"diet": "nonveg", "allergens": [], "city": "Hyderabad", "budget": 1000})
    uc = make_client({"diet": "jain", "allergens": ["dairy"], "city": "Mumbai", "budget": 400})

    async def probe_user(client, expected_city: str):
        async with httpx.AsyncClient(headers={"Authorization": client.headers["Authorization"]}, trust_env=False) as hc, \
            streamable_http_client(f"{server_url}/mcp", http_client=hc) as (r, w, _), \
            ClientSession(r, w) as s:
            await s.initialize()
            sr = await s.call_tool("search_restaurants", {"limit": 2})
            assert not sr.isError
            cities = {rest["city"] for rest in sr.structuredContent["restaurants"]}
            assert cities <= {expected_city}
            return sr.structuredContent["restaurants"]

    ra, rb, rc = await asyncio.gather(
        probe_user(ua, "Bengaluru"),
        probe_user(ub, "Hyderabad"),
        probe_user(uc, "Mumbai"),
    )
    assert all(r["city"] == "Bengaluru" for r in ra)
    assert all(r["city"] == "Hyderabad" for r in rb)
    assert all(r["city"] == "Mumbai" for r in rc)
