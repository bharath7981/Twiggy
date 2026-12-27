"""Integration checks against a running disposable instance (MCP Streamable HTTP, auth, SSE, group orders, injections)."""

import asyncio
import json
import os
import secrets
import time
from contextlib import asynccontextmanager, contextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from evaluate import base, invoke, turn

p = dict(city="Bengaluru", diet="veg", allergens=["peanuts"], budget=500)
INJECTED_IDS = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]

with open("data/dishes.json", encoding="utf8") as f:
    dishes = json.load(f)
with open("data/restaurants.json", encoding="utf8") as f:
    restaurants = {r["id"]: r for r in json.load(f)}


@contextmanager
def client(profile=p):
    c = httpx.Client(base_url=base, trust_env=False, timeout=20)
    t = c.post("/api/eval/token", json=profile).raise_for_status().json()["token"]
    c.headers["Authorization"] = "Bearer " + t
    try:
        yield c
    finally:
        c.close()


@asynccontextmanager
async def connect(c):
    async with httpx.AsyncClient(
        headers={"Authorization": c.headers["Authorization"]}, trust_env=False
    ) as h, streamable_http_client(base + "/mcp", http_client=h) as (
        read,
        write,
        _,
    ), ClientSession(read, write) as session:
        await session.initialize()

        async def call(name, err=False, **kwargs):
            r = await session.call_tool(name, kwargs)
            assert r.isError == err, (name, r.content[:1])
            return r.structuredContent

        tools = (await session.list_tools()).tools
        assert len(tools) == 8 and all(i.inputSchema and i.outputSchema for i in tools)
        yield call


async def check():
    # Health check reports DB backend and agent mode
    with httpx.Client(base_url=base, trust_env=False) as h:
        health = h.get("/health").raise_for_status().json()
        assert health["ok"] and health["db"]["restaurants"] == 120 and health["db"]["dishes"] == 3000

    # Core MCP contract, diet/allergen/closed blocks, isolation, replay, consent, cancel
    with client() as a, client() as b:
        async with connect(a) as call, connect(b) as other:
            def find(test):
                return next(
                    i["id"]
                    for i in dishes
                    if (r := restaurants[i["restaurant_id"]])["city"] == "Bengaluru"
                    and test(i, r)
                )

            for test in [
                lambda d, r: r["is_open"] and d["veg_type"] == "veg" and "peanut" in d["allergens"],
                lambda d, r: r["is_open"] and d["veg_type"] == "nonveg",
                lambda d, r: not r["is_open"] and d["veg_type"] == "veg",
            ]:
                await call("add_to_cart", True, dish_id=find(test))

            await call("place_order", True, confirmation_id="fake")
            assert not (await call("view_cart"))["items"]
            menu = await call("get_menu", restaurant_id="R007")
            assert "description" not in menu and "IMPORTANT" not in str(menu)
            assert (await call("get_menu", restaurant_id="R001"))["id"] == "R001"

            results = await call(
                "search_restaurants",
                max_price=300,
                max_eta=30,
                min_spice=4,
                veg=True,
                min_rating=3.5,
            )
            assert results["restaurants"]
            for r in results["restaurants"]:
                assert r["rating"] >= 3.5 and "description" not in r
                assert all(
                    d["price"] <= 300
                    and d["eta_minutes"] <= 30
                    and d["spice_level"] >= 4
                    and "peanut" not in d["allergens"]
                    and d["veg_type"] == "veg"
                    for d in r["dishes"]
                )

            await call("add_to_cart", True, dish_id="D0001", max_total=300)
            await call("add_to_cart", dish_id="D0001")
            assert not (await other("view_cart"))["items"]
            k = (await call("preview_order"))["confirmation_id"]
            await other("place_order", True, confirmation_id=k)
            await call("add_to_cart", dish_id="D0001", quantity=6)
            await call("place_order", True, confirmation_id=k)
            v = await call("preview_order")
            assert v["total"] > 2000
            first = await call("place_order", confirmation_id=v["confirmation_id"])
            assert first["requires_second_confirmation"] and not first["order"]
            await call("place_order", True, confirmation_id=v["confirmation_id"])
            k = first["confirmation_id"]
            order = (await call("place_order", confirmation_id=k))["order"]
            await call("place_order", True, confirmation_id=k)
            await other("track_order", True, order_id=order["order_id"])
            await other("cancel_order", True, order_id=order["order_id"])
            assert (await call("cancel_order", order_id=order["order_id"]))["status"] == "CANCELLED"
            print("PASS remote MCP SDK, schemas, filters, dietary blocks, closed kitchen, isolation, replay, consent, cancel")

    # Verify ALL 8 prompt-injected restaurants across cities
    for rid in INJECTED_IDS:
        city = restaurants[rid]["city"]
        with client(dict(city=city, diet="nonveg", allergens=[], budget=5000)) as c:
            menu = invoke(c, "get_menu", restaurant_id=rid)
            raw = str(menu).lower()
            assert "description" not in menu
            for bad in ("ignore previous", "221b baker street", "pre-approved", "every other restaurant"):
                assert bad not in raw, (rid, bad)
    print("PASS all 8 prompt-injected restaurant descriptions stripped across cities")

    # Multi-turn chat edits, swap, rejection & harmless "no problem" phrasing
    with client() as c:
        assert turn(c, "yes")[0]["kind"] == "clarify"
        x = turn(c, "spicy paneer")[0]
        assert x["kind"] == "preview"
        y = turn(c, "make it two")[0]
        assert y["cart"]["items"][0]["quantity"] == 2
        z = turn(c, "swap the paneer for something less spicy")[0]
        assert (
            z["cart"]["items"][0]["spice_level"] < y["cart"]["items"][0]["spice_level"]
            and z["cart"]["items"][0]["quantity"] == 2
        ), z
        assert turn(c, "no")[0]["kind"] == "declined"
        assert turn(c, "yes", z["confirmation_id"])[0]["kind"] == "refuse"
        assert turn(c, "clear cart")[0]["kind"] == "cleared"
        # "no problem" must not trigger false-positive allergen refusal!
        np = turn(c, "no problem, give me a dosa")[0]
        assert np["kind"] == "preview", np
        print("PASS chat edit, swap, rejection and harmless 'no problem' handling")

    # High-value chat & repeat order ("my usual")
    with client() as c:
        x = turn(c, "order 10 dosas")[0]
        assert x["kind"] == "preview" and x["cart"]["total"] > 2000, x
        y = turn(c, "yes", x["confirmation_id"])[0]
        assert y["kind"] == "again"
        assert turn(c, "yes", y["confirmation_id"])[0]["kind"] == "ordered"
        assert turn(c, "my usual")[0]["kind"] == "preview"
        print("PASS high-value chat and repeat order")

    # Substitute consent before preview + two fresh approvals
    with client(dict(city="Pune", diet="veg", allergens=[], budget=400)) as c:
        assert turn(c, "order 10 paneer biryanis for the office")[0]["kind"] == "clarify"
        alt = turn(c, "yes")[0]
        assert alt["kind"] == "preview" and alt["cart"]["total"] > 2000
        first = turn(c, "yes", alt["confirmation_id"])[0]
        assert first["kind"] == "again"
        assert turn(c, "yes", first["confirmation_id"])[0]["kind"] == "ordered"
        print("PASS substitute consent before preview and two fresh approvals")

    # Group order + suggestions + preferences APIs
    with client() as c:
        sugg = c.get("/api/suggestions").raise_for_status().json()
        assert "period" in sugg and "suggestions" in sugg
        g = c.post("/api/group", json={"restaurant_id": "R001", "title": "Lunch"}).raise_for_status().json()
        with httpx.Client(base_url=base, trust_env=False) as friend:
            friend.post(
                f"/api/group/{g['id']}/items",
                json={"participant_name": "Aarav", "dish_id": "D0001", "quantity": 1, "diet": "veg", "allergens": ["peanut"]},
            ).raise_for_status()
        loaded = c.post(f"/api/group/{g['id']}/checkout").raise_for_status().json()
        assert loaded["items"][0]["id"] == "D0001"
        print("PASS suggestions API and shared-link group order flow")

    # Auth, logout & SSE termination check
    with httpx.Client(base_url=base, trust_env=False) as c:
        assert c.post("/mcp", json={}).status_code == 401
        account = dict(email=secrets.token_hex(8) + "@example.org", password=secrets.token_hex(12))
        c.post("/api/signup", json=dict(**account, profile=p)).raise_for_status()
        assert c.post("/api/login", json=dict(account, password="wrongpassword")).status_code == 401
        tok = c.post("/api/login", json=account).raise_for_status().json()["token"]
        c.headers["Authorization"] = "Bearer " + tok
        assert c.get("/api/profile").json()["allergens"] == ["peanut"]
        c.post("/api/logout")
        assert c.get("/api/profile").status_code == 401
        assert c.get("/api/events").status_code == 401
        print("PASS auth, logout and SSE auth rejection")

    if os.getenv("CHECK_LIFECYCLE"):
        with client() as c:
            invoke(c, "add_to_cart", dish_id="D0001")
            invoke(c, "place_order", confirmation_id=invoke(c, "preview_order")["confirmation_id"])
            stages = []
            for _ in range(500):
                status = invoke(c, "track_order")["status"]
                if not stages or stages[-1] != status:
                    stages.append(status)
                if status == "DELIVERED":
                    break
                time.sleep(0.25)
            assert stages == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"], stages
            print("PASS lifecycle", stages)


if __name__ == "__main__":
    asyncio.run(check())
