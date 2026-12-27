"""Categories C, D, E: Live JSON Schema validation & structured error code tests over MCP."""

from __future__ import annotations

import httpx
import jsonschema
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@pytest.mark.asyncio
async def test_mcp_structured_outputs_conform_to_output_schemas(server_url: str, make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    async with httpx.AsyncClient(headers={"Authorization": c.headers["Authorization"]}, trust_env=False) as hc, \
        streamable_http_client(f"{server_url}/mcp", http_client=hc) as (r, w, _), \
        ClientSession(r, w) as s:
        await s.initialize()
        schemas = {t.name: t.outputSchema for t in (await s.list_tools()).tools}

        def check(name: str, res):
            assert not res.isError, f"{name} failed: {res.content}"
            jsonschema.validate(instance=res.structuredContent, schema=schemas[name])
            return res.structuredContent

        sr = check("search_restaurants", await s.call_tool("search_restaurants", {"veg": True, "limit": 2, "offset": 0}))
        assert len(sr["restaurants"]) <= 2
        assert sr["total_restaurants"] >= len(sr["restaurants"])

        rid = sr["restaurants"][0]["id"]
        menu = check("get_menu", await s.call_tool("get_menu", {"restaurant_id": rid}))
        did = menu["dishes"][0]["id"]

        check("view_cart", await s.call_tool("view_cart", {}))
        check("add_to_cart", await s.call_tool("add_to_cart", {"dish_id": did, "quantity": 1}))
        pv = check("preview_order", await s.call_tool("preview_order", {}))
        pl = check("place_order", await s.call_tool("place_order", {"confirmation_id": pv["confirmation_id"]}))
        oid = pl["order"]["order_id"]
        check("track_order", await s.call_tool("track_order", {"order_id": oid}))
        check("cancel_order", await s.call_tool("cancel_order", {"order_id": oid}))


@pytest.mark.asyncio
async def test_mcp_business_error_codes_and_pagination_guards(server_url: str, make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    async with httpx.AsyncClient(headers={"Authorization": c.headers["Authorization"]}, trust_env=False) as hc, \
        streamable_http_client(f"{server_url}/mcp", http_client=hc) as (r, w, _), \
        ClientSession(r, w) as s:
        await s.initialize()
        bad_r = await s.call_tool("get_menu", {"restaurant_id": "R999"})
        assert bad_r.isError and "RESTAURANT_NOT_FOUND" in bad_r.content[0].text

        bad_d = await s.call_tool("add_to_cart", {"dish_id": "D9999"})
        assert bad_d.isError and "DISH_NOT_FOUND" in bad_d.content[0].text

        empty_pv = await s.call_tool("preview_order", {})
        assert empty_pv.isError and "EMPTY_CART" in empty_pv.content[0].text

        bad_ord = await s.call_tool("track_order", {"order_id": "does-not-exist"})
        assert bad_ord.isError and "ORDER_NOT_FOUND" in bad_ord.content[0].text

        # Pagination validation
        bad_lim = await s.call_tool("search_restaurants", {"limit": 0})
        assert bad_lim.isError and "INVALID_FILTER" in bad_lim.content[0].text
