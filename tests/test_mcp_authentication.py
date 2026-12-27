"""Category B: MCP authentication checks (missing, invalid, revoked, eval tokens)."""

from __future__ import annotations

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def test_mcp_revoked_token_rejected(server_url: str, make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
    assert c.post("/api/logout").status_code == 200
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_mcp_eval_token_works_immediately_all_diets(server_url: str, make_client):
    for diet in ("veg", "jain", "eggetarian", "nonveg"):
        c = make_client({"diet": diet, "allergens": [], "city": "Hyderabad", "budget": 500})
        async with httpx.AsyncClient(headers={"Authorization": c.headers["Authorization"]}, trust_env=False) as hc, \
            streamable_http_client(f"{server_url}/mcp", http_client=hc) as (r, w, _), \
            ClientSession(r, w) as s:
            await s.initialize()
            vc = await s.call_tool("view_cart", {})
            assert not vc.isError
            assert vc.structuredContent["items"] == []
            assert vc.structuredContent["currency"] == "INR"


def test_mcp_missing_and_malformed_bearer_headers(server_url: str):
    with httpx.Client(base_url=server_url, trust_env=False, timeout=10.0) as hc:
        assert hc.post("/mcp", json={}).status_code == 401
        assert hc.post("/mcp", headers={"Authorization": "Basic abc"}, json={}).status_code == 401
        assert hc.post("/mcp", headers={"Authorization": "Bearer"}, json={}).status_code == 401
