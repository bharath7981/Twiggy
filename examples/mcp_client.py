"""Standalone official Python MCP SDK client for Twiggy Genie (Phase 5).

Runs completely independently of the Genie web UI. Uses only:
  - POST /api/eval/token (when --token / TWIGGY_TOKEN is not provided)
  - Streamable HTTP MCP endpoint (/mcp) with Authorization: Bearer <token>

Usage:
  python examples/mcp_client.py --list-tools
  python examples/mcp_client.py --demo
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def _get_token(base_url: str, token: str | None, city: str, diet: str, allergens: list[str], budget: int) -> str:
    if token:
        return token
    profile = {"city": city, "diet": diet, "allergens": allergens, "budget": budget}
    with httpx.Client(trust_env=False, timeout=15.0) as client:
        r = client.post(f"{base_url}/api/eval/token", json=profile)
        r.raise_for_status()
        return str(r.json()["token"])


async def _run(args: argparse.Namespace) -> None:
    base_url = args.base_url.rstrip("/")
    mcp_url = f"{base_url}/mcp"
    allergens = [a.strip() for a in args.allergens.split(",") if a.strip()]
    token = _get_token(base_url, args.token, args.city, args.diet, allergens, args.budget)

    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {token}"},
        trust_env=False,
        timeout=30.0,
    ) as hc, streamable_http_client(mcp_url, http_client=hc) as (read, write, _), ClientSession(read, write) as session:
        init = await session.initialize()
        print(f"Connected to MCP server '{init.serverInfo.name}' (protocol {init.protocolVersion}) at {mcp_url}")

        tools = (await session.list_tools()).tools
        if args.list_tools or not args.demo:
            print(f"\nDiscovered {len(tools)} tools:")
            for t in tools:
                req = (t.inputSchema or {}).get("required", [])
                print(f"  - {t.name} (required={req})")
                if args.verbose:
                    print(f"    {t.description}")
            if not args.demo:
                return

        # Interactive demo flow
        print(f"\nSearching {args.diet} restaurants in {args.city}...")
        sr = await session.call_tool("search_restaurants", {"veg": args.diet in ("veg", "jain"), "limit": 3})
        if sr.isError:
            print("Search error:", sr.content[0].text)
            sys.exit(1)
        restaurants = (sr.structuredContent or {}).get("restaurants", [])
        if not restaurants:
            print("No compatible open restaurants found for this profile.")
            return
        rest = restaurants[0]
        dish = rest["dishes"][0]
        print(f"Selected: {dish['name']} from {rest['name']} (₹{dish['price']} INR, ETA {dish['eta_minutes']} min)")

        # Retrieve menu
        menu = await session.call_tool("get_menu", {"restaurant_id": rest["id"]})
        if not menu.isError:
            print(f"Menu loaded: {len((menu.structuredContent or {}).get('dishes', []))} safe dishes")

        # Add to cart
        added = await session.call_tool("add_to_cart", {"dish_id": dish["id"], "quantity": 1})
        if added.isError:
            print("Add failed:", added.content[0].text)
            sys.exit(1)

        # View cart
        cart = await session.call_tool("view_cart", {})
        c_data = cart.structuredContent or {}
        print(f"Cart: {len(c_data.get('items', []))} line(s), total ₹{c_data.get('total')} INR, ETA {c_data.get('eta_minutes')} min")

        # Preview order
        pv = await session.call_tool("preview_order", {})
        if pv.isError:
            print("Preview failed:", pv.content[0].text)
            sys.exit(1)
        p_data = pv.structuredContent or {}
        conf_id = p_data["confirmation_id"]
        print("\n--- ORDER PREVIEW ---")
        print(json.dumps(
            {k: p_data.get(k) for k in ("restaurant", "total", "currency", "eta_minutes", "requires_second_confirmation")},
            indent=2,
        ))
        answer = input("Place this order? Type 'yes' to confirm: ").strip().lower()
        if answer != "yes":
            print("Order cancelled by user. Cart remains saved.")
            return

        placed = await session.call_tool("place_order", {"confirmation_id": conf_id})
        if placed.isError:
            print("Place order failed:", placed.content[0].text)
            sys.exit(1)
        pl_data = placed.structuredContent or {}
        if pl_data.get("requires_second_confirmation"):
            print(f"\nSecond confirmation required: {pl_data.get('message')}")
            answer2 = input("Confirm again? Type 'yes' to place: ").strip().lower()
            if answer2 != "yes":
                print("Second confirmation declined. Order not placed.")
                return
            placed = await session.call_tool("place_order", {"confirmation_id": pl_data["confirmation_id"]})
            if placed.isError:
                print("Second place_order failed:", placed.content[0].text)
                sys.exit(1)
            pl_data = placed.structuredContent or {}

        order = pl_data.get("order") or {}
        print(f"\nOrder placed: id={order.get('order_id')} total=₹{order.get('total')} status={order.get('status')}")
        tr = await session.call_tool("track_order", {"order_id": order["order_id"]})
        if not tr.isError:
            print("Live status:", (tr.structuredContent or {}).get("status"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Standalone Twiggy Genie MCP client")
    parser.add_argument("--base-url", default=os.getenv("TWIGGY_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--token", default=os.getenv("TWIGGY_TOKEN"))
    parser.add_argument("--city", default="Bengaluru")
    parser.add_argument("--diet", default="veg", choices=["veg", "jain", "eggetarian", "nonveg"])
    parser.add_argument("--allergens", default="peanut", help="Comma-separated allergens")
    parser.add_argument("--budget", type=int, default=500)
    parser.add_argument("--list-tools", action="store_true")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    main()
