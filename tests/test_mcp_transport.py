"""Categories A & C: MCP transport, exact /mcp path, reconnection, tool discovery & annotations."""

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


@pytest.mark.asyncio
async def test_mcp_exact_path_protocol_discovery_and_annotations(server_url: str, make_client):
    c = make_client({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    async with httpx.AsyncClient(headers={"Authorization": c.headers["Authorization"]}, trust_env=False) as hc, \
        streamable_http_client(f"{server_url}/mcp", http_client=hc) as (r, w, _), \
        ClientSession(r, w) as s:
        init = await s.initialize()
        assert init.protocolVersion
        assert init.serverInfo.name == "Twiggy"
        assert init.instructions and "preview_order" in init.instructions

        tools = (await s.list_tools()).tools
        assert {t.name for t in tools} == REQUIRED_TOOLS
        by_name = {t.name: t for t in tools}
        for name, tool in by_name.items():
            assert tool.description and len(tool.description) >= 20
            assert tool.inputSchema and tool.outputSchema
            assert tool.annotations is not None
        assert by_name["search_restaurants"].annotations.readOnlyHint is True
        assert by_name["get_menu"].annotations.readOnlyHint is True
        assert by_name["view_cart"].annotations.readOnlyHint is True
        assert by_name["track_order"].annotations.readOnlyHint is True
        assert by_name["place_order"].annotations.destructiveHint is True
        assert by_name["cancel_order"].annotations.destructiveHint is True
        assert "confirmation_id" in by_name["place_order"].inputSchema.get("required", [])
        assert "order_id" in by_name["cancel_order"].inputSchema.get("required", [])


@pytest.mark.asyncio
async def test_mcp_reconnection_preserves_cart_and_pending_state(server_url: str, make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    headers = {"Authorization": c.headers["Authorization"]}

    # First connection adds & previews
    async with httpx.AsyncClient(headers=headers, trust_env=False) as hc, \
        streamable_http_client(f"{server_url}/mcp", http_client=hc) as (r, w, _), \
        ClientSession(r, w) as s:
        await s.initialize()
        assert not (await s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})).isError
        pv = await s.call_tool("preview_order", {})
        conf_id = pv.structuredContent["confirmation_id"]

    # Brand new connection with same bearer token sees cart & can complete checkout
    async with httpx.AsyncClient(headers=headers, trust_env=False) as hc, \
        streamable_http_client(f"{server_url}/mcp", http_client=hc) as (r, w, _), \
        ClientSession(r, w) as s:
        await s.initialize()
        vc = await s.call_tool("view_cart", {})
        assert vc.structuredContent["items"][0]["id"] == "D0001"
        pl = await s.call_tool("place_order", {"confirmation_id": conf_id})
        assert not pl.isError and pl.structuredContent["order"]["total"] == 343


def test_mcp_wrong_path_and_invalid_body_handled(server_url: str, make_client):
    c = make_client()
    # /mcp/mcp must not act as an MCP endpoint
    assert c.post("/mcp/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).status_code == 404
    # Non-JSON body rejected safely
    r = c.post("/mcp", content="not-json", headers={"Content-Type": "application/json"})
    assert r.status_code in (400, 406, 415)
