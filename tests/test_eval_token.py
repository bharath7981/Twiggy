"""Mandatory evaluation token contract tests (Phase 2)."""

from __future__ import annotations

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_eval_token_creates_fresh_profile_and_empty_cart(server_url: str, diet: str):
    payload = {"diet": diet, "allergens": ["peanut", "dairy"], "city": "Hyderabad", "budget": 500}
    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as c:
        r1 = c.post("/api/eval/token", json=payload).raise_for_status().json()
        r2 = c.post("/api/eval/token", json=payload).raise_for_status().json()
        assert "token" in r1 and "token" in r2
        assert r1["token"] != r2["token"]

        h1 = {"Authorization": f"Bearer {r1['token']}"}
        prof = c.get("/api/profile", headers=h1).raise_for_status().json()
        assert prof["diet"] == diet
        assert prof["city"] == "Hyderabad"
        assert prof["allergens"] == ["dairy", "peanut"]
        assert prof["budget"] == 500
        assert prof["lat"] is None and prof["lng"] is None

        cart = c.post("/api/view_cart/invoke", headers=h1, json={}).raise_for_status().json()
        assert cart["items"] == [] and cart["total"] == 0
        assert c.get("/api/orders", headers=h1).raise_for_status().json()["orders"] == []
        # No pending confirmation exists
        assert c.post("/api/place_order/invoke", headers=h1, json={"confirmation_id": "none"}).status_code == 400


def test_eval_token_default_budget_and_validation(server_url: str):
    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as c:
        tok = c.post(
            "/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru"}
        ).raise_for_status().json()["token"]
        prof = c.get("/api/profile", headers={"Authorization": f"Bearer {tok}"}).raise_for_status().json()
        assert prof["budget"] == 500

        assert c.post("/api/eval/token", json={"diet": "keto", "city": "Bengaluru"}).status_code == 422
        assert c.post("/api/eval/token", json={"diet": "veg", "city": "Atlantis"}).status_code == 422
        assert c.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru", "budget": 0}).status_code == 422
        assert c.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru", "allergens": ["kryptonite"]}).status_code == 422


@pytest.mark.asyncio
async def test_eval_token_works_immediately_with_mcp(server_url: str):
    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as c:
        tok = c.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Hyderabad", "budget": 500},
        ).raise_for_status().json()["token"]
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {tok}"}, trust_env=False) as h, \
        streamable_http_client(f"{server_url}/mcp", http_client=h) as (r, w, _), \
        ClientSession(r, w) as session:
        await session.initialize()
        res = await session.call_tool("view_cart", {})
        assert not res.isError and res.structuredContent["items"] == []
