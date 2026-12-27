"""Category G: Direct MCP guardrail enforcement over Streamable HTTP."""

from __future__ import annotations

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from tests.conftest import chat_turn


@pytest.mark.asyncio
async def test_mcp_enforces_guardrails_and_active_constraints(server_url: str, make_client, dataset):
    c = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000})
    # Establish active dairy exclusion & budget limit via chat on a paneer cart
    r1, _ = chat_turn(c, "Order paneer")
    assert r1["kind"] == "preview"
    old_key = r1["confirmation_id"]
    r2, _ = chat_turn(c, "Make it two without dairy")
    assert r2["kind"] == "refuse"

    async with httpx.AsyncClient(headers={"Authorization": c.headers["Authorization"]}, trust_env=False) as hc, \
        streamable_http_client(f"{server_url}/mcp", http_client=hc) as (rx, wx, _), \
        ClientSession(rx, wx) as sess:
        await sess.initialize()

        # view_cart reflects active conflict and blocks checkout
        vc = await sess.call_tool("view_cart", {})
        assert not vc.isError
        assert vc.structuredContent["can_checkout"] is False

        # preview_order & place_order blocked
        assert (await sess.call_tool("preview_order", {})).isError
        assert (await sess.call_tool("place_order", {"confirmation_id": old_key})).isError

        # Direct MCP add of non-veg or peanut dish blocked
        open_blr = {r["id"] for r in dataset["restaurants"] if r["city"] == "Bengaluru" and r["is_open"]}
        nv = next(d["id"] for d in dataset["dishes"] if d["restaurant_id"] in open_blr and d["veg_type"] == "nonveg")
        assert (await sess.call_tool("add_to_cart", {"dish_id": nv, "quantity": 1})).isError

        # Recovery via removal works even when cart has conflicts!
        bad_id = vc.structuredContent["items"][0]["id"]
        rm = await sess.call_tool("add_to_cart", {"dish_id": bad_id, "quantity": 0, "mode": "set"})
        assert not rm.isError
        assert rm.structuredContent["items"] == []
