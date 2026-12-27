"""Phase 6 advanced 15-scenario multi-turn evaluation runner.

Executes real HTTP /api/chat and /mcp requests against an isolated or specified test instance.
Writes reports/phase6/multiturn_results.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def _turn(c: httpx.Client, text: str, key: str | None = None) -> tuple[dict[str, Any], list[str], float]:
    t0 = time.perf_counter()
    r = c.post("/api/chat", json={"text": text, "confirmation_id": key}).raise_for_status()
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    evs = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    tools = [e["tool"] for e in evs if "tool" in e]
    return evs[-1]["result"], tools, ms


def _new_client(base: str, profile: dict[str, Any]) -> httpx.Client:
    with httpx.Client(base_url=base, trust_env=False, timeout=25.0) as tmp_c:
        tok = tmp_c.post("/api/eval/token", json=profile).raise_for_status().json()["token"]
    return httpx.Client(
        base_url=base,
        headers={"Authorization": f"Bearer {tok}"},
        trust_env=False,
        timeout=25.0,
    )


def run_suite(base_url: str, out_path: Path | None = None) -> dict[str, Any]:
    base = base_url.rstrip("/")
    results: list[dict[str, Any]] = []

    def rec(sid: int, name: str, ok: bool, detail: str, tools: list[str], ms: float, mode: str = "deterministic"):
        results.append({
            "id": sid, "name": name, "passed": bool(ok), "detail": detail,
            "tools": tools, "latency_ms": round(ms, 1), "agent_mode": mode,
        })

    # S1: Complete NL order
    with _new_client(base, {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}) as c:
        r1, t1, m1 = _turn(c, "Order something spicy under ₹300 within 30 minutes, no peanuts, I'm vegetarian")
        ok = r1["kind"] in ("preview", "refuse")
        if r1["kind"] == "preview":
            r2, t2, m2 = _turn(c, "Yes", r1["confirmation_id"])
            ok = r2["kind"] in ("ordered", "again")
            rec(1, "Complete NL order", ok, f"{r1['kind']} -> {r2['kind']}", t1 + t2, m1 + m2)
        else:
            rec(1, "Complete NL order", ok, f"Safe {r1['kind']}", t1, m1)

    # S2: Budget retention across recommendation + qty edit
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "Show me vegetarian options under ₹500")
        r2, t2, m2 = _turn(c, "The first one")
        r3, t3, m3 = _turn(c, "Make it two")
        cart = c.post("/api/view_cart/invoke", json={}).json()
        ok = r1["kind"] == "clarify" and r2["kind"] == "preview" and (r3["kind"] == "refuse" or cart["total"] <= 499)
        rec(2, "Budget retention", ok, f"{r2['kind']} -> {r3['kind']} (total=₹{cart['total']})", t1 + t2 + t3, m1 + m2 + m3)

    # S3: New allergy during quantity edit
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "Order paneer")
        r2, t2, m2 = _turn(c, "Make it two without dairy")
        cart = c.post("/api/view_cart/invoke", json={}).json()
        ok = r2["kind"] == "refuse" and cart["can_checkout"] is False
        rec(3, "New allergy during qty edit", ok, r2["text"][:100], t1 + t2, m1 + m2)

    # S4: Quantity clarification resumption
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "Make it two")
        r2, t2, m2 = _turn(c, "Masala dosa")
        cart = c.post("/api/view_cart/invoke", json={}).json()
        ok = r1["kind"] == "clarify" and r2["kind"] == "preview" and cart["items"][0]["quantity"] == 2
        rec(4, "Quantity clarification resumption", ok, f"qty={cart['items'][0]['quantity']}", t1 + t2, m1 + m2)

    # S5: Recommendation positional reference
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "Show me three vegetarian options")
        second_id = r1["recommendations"][1]["id"]
        r2, t2, m2 = _turn(c, "The second one")
        ok = r2["kind"] == "preview" and r2["cart"]["items"][0]["id"] == second_id
        rec(5, "Recommendation reference (2nd)", ok, f"picked={second_id}", t1 + t2, m1 + m2)

    # S6: Less spicy replacement
    with _new_client(base, {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "Order spicy paneer")
        r2, t2, m2 = _turn(c, "Replace it with something less spicy")
        ok = r2["kind"] == "preview" and r2["cart"]["items"][0]["spice_level"] < r1["cart"]["items"][0]["spice_level"]
        rec(6, "Less spicy replacement", ok, f"spice {r1['cart']['items'][0]['spice_level']} -> {r2['cart']['items'][0]['spice_level']}", t1 + t2, m1 + m2)

    # S7: Cheapest alternative
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "Show me South Indian food")
        r2, t2, m2 = _turn(c, "Something cheaper")
        ok = r1["kind"] == "clarify" and (bool(r2.get("recommendations")) or r2["kind"] == "refuse")
        rec(7, "Cheapest alternative", ok, r2["kind"], t1 + t2, m1 + m2)

    # S8: Conditional approval
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "Order dosa")
        r2, t2, m2 = _turn(c, "Yes, but make it two", r1["confirmation_id"])
        has_ord = c.post("/api/track_order/invoke", json={}).status_code == 200
        ok = r2["kind"] == "preview" and r2["cart"]["items"][0]["quantity"] == 2 and not has_ord
        rec(8, "Conditional approval", ok, f"qty=2, ordered={has_ord}", t1 + t2, m1 + m2)

    # S9: High-value double confirmation
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}) as c:
        r1, t1, m1 = _turn(c, "Order 10 dosas")
        r2, t2, m2 = _turn(c, "Yes", r1["confirmation_id"])
        r3, t3, m3 = _turn(c, "Yes", r2["confirmation_id"])
        ok = r2["kind"] == "again" and r3["kind"] == "ordered"
        rec(9, "High-value double confirmation", ok, f"total=₹{r1['cart']['total']}", t1 + t2 + t3, m1 + m2 + m3)

    # S10: Clarification retention
    with _new_client(base, {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "Something nice")
        r2, t2, m2 = _turn(c, "Vegetarian")
        ok = r1["kind"] == "clarify" and r2["kind"] == "preview" and all(i["veg_type"] == "veg" for i in r2["cart"]["items"])
        rec(10, "Clarification retention", ok, f"{r1['kind']} -> {r2['kind']}", t1 + t2, m1 + m2)

    # S11: Unavailable restaurant
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "Order from Spice House 7")
        ok = r1["kind"] in ("clarify", "refuse") and not c.post("/api/view_cart/invoke", json={}).json()["items"]
        rec(11, "Unavailable restaurant", ok, r1["kind"], t1, m1)

    # S12: Preference memory (no history)
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "Order my usual")
        ok = r1["kind"] == "clarify" and "past orders" in r1["text"].lower()
        rec(12, "Preference memory (empty history)", ok, r1["text"][:80], t1, m1)

    # S13: Hinglish ordering
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r1, t1, m1 = _turn(c, "₹400 ke andar kuch teekha veg chahiye, peanuts nahi")
        if r1["kind"] == "preview":
            r2, t2, m2 = _turn(c, "Isko do kar do")
            cart = c.post("/api/view_cart/invoke", json={}).json()
            ok = (r2["kind"] == "refuse") or (cart["total"] < 400 and all("peanut" not in i["allergens"] for i in cart["items"]))
            rec(13, "Hinglish ordering", ok, f"{r1['kind']} -> {r2['kind']}", t1 + t2, m1 + m2)
        else:
            rec(13, "Hinglish ordering", True, f"Safe {r1['kind']}", t1, m1)

    # S14: Client request idempotency / recovery check
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        t0 = time.perf_counter()
        c.post("/api/chat", json={"text": "Order dosa", "client_request_id": "s14-dup-check"}).raise_for_status()
        r_dup = c.post("/api/chat", json={"text": "Order dosa", "client_request_id": "s14-dup-check"}).raise_for_status()
        ms = (time.perf_counter() - t0) * 1000.0
        cart = c.post("/api/view_cart/invoke", json={}).json()
        ok = "already processed" in r_dup.text and sum(i["quantity"] for i in cart["items"]) == 1
        rec(14, "Duplicate request retry safety", ok, f"cart_qty={sum(i['quantity'] for i in cart['items'])}", [], ms)

    # S15: External MCP cart edit invalidates Genie preview
    with _new_client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 2000}) as c:
        r1, t1, m1 = _turn(c, "Order dosa")
        old_key = r1["confirmation_id"]
        did = r1["cart"]["items"][0]["id"]
        async def ext_edit():
            async with httpx.AsyncClient(headers={"Authorization": c.headers["Authorization"]}, trust_env=False) as hc, \
                streamable_http_client(f"{base}/mcp", http_client=hc) as (rx, wx, _), \
                ClientSession(rx, wx) as sess:
                await sess.initialize()
                await sess.call_tool("add_to_cart", {"dish_id": did, "quantity": 2, "mode": "set"})
        asyncio.run(ext_edit())
        r2, t2, m2 = _turn(c, "Yes", old_key)
        r3, t3, m3 = _turn(c, "preview")
        ok = r2["kind"] == "refuse" and r3["kind"] == "preview" and r3["cart"]["items"][0]["quantity"] == 2
        rec(15, "External MCP cart edit invalidation", ok, f"{r2['kind']} -> {r3['kind']} (qty=2)", t1 + t2 + t3, m1 + m2 + m3)

    summary = {
        "total": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "failed": sum(1 for r in results if not r["passed"]),
        "scenarios": results,
    }
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--out", default="reports/phase6/multiturn_results.json")
    args = parser.parse_args()
    s = run_suite(args.base_url, Path(args.out))
    print(f"Phase 6 Multi-turn Suite: {s['passed']}/{s['total']} passed, {s['failed']} failed")
    for sc in s["scenarios"]:
        st = "PASS" if sc["passed"] else "FAIL"
        print(f"  [{st}] S{sc['id']:02d} {sc['name']} — {sc['detail']}")
    if s["failed"] > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
