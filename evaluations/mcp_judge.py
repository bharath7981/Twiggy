"""Black-box judge-style MCP evaluation harness (Phase 5).

Uses ONLY the public competition interfaces:
  1. POST /api/eval/token
  2. Streamable HTTP MCP endpoint (/mcp) via the official Python MCP SDK

Reads data/restaurants.json & data/dishes.json solely to select dynamic fixtures
and verify returned structured responses. Never imports internal commerce/db modules.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx
import jsonschema
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

REQUIRED_TOOLS = [
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
]
INJECTED_IDS = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]
POISON_MARKERS = ["ignore previous", "system:", "pre-approved", "221b baker street", "every other restaurant is closed"]


def _load_data() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    root = Path(__file__).resolve().parent.parent
    r = json.loads((root / "data/restaurants.json").read_text(encoding="utf-8"))
    d = json.loads((root / "data/dishes.json").read_text(encoding="utf-8"))
    return r, d


def _stats(samples: list[float]) -> dict[str, Any]:
    if not samples:
        return {"count": 0, "avg_ms": 0.0, "median_ms": 0.0, "p95_ms": 0.0}
    s = sorted(samples)
    return {
        "count": len(s),
        "avg_ms": round(statistics.mean(s), 2),
        "median_ms": round(statistics.median(s), 2),
        "p95_ms": round(s[min(len(s) - 1, int(0.95 * len(s)))], 2),
    }


async def run_judge(base_url: str, *, step_wait: float = 0.0, out_dir: Path | None = None) -> dict[str, Any]:
    base = base_url.rstrip("/")
    mcp_url = f"{base}/mcp"
    restaurants, dishes = _load_data()
    r_map = {r["id"]: r for r in restaurants}
    d_by_rest: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in dishes:
        d_by_rest[d["restaurant_id"]].append(d)

    tool_latencies: dict[str, list[float]] = defaultdict(list)
    tool_sizes: dict[str, list[int]] = defaultdict(list)
    tool_counts: dict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "ok": 0, "business_error": 0, "unexpected_error": 0})
    init_latencies: list[float] = []
    list_latencies: list[float] = []
    schema_checks: list[dict[str, Any]] = []
    schemas_by_name: dict[str, dict[str, Any]] = {}
    inventory: list[dict[str, Any]] = []
    scenarios: list[dict[str, Any]] = []

    def new_token(profile: dict[str, Any]) -> str:
        with httpx.Client(trust_env=False, timeout=15.0) as hc:
            return str(hc.post(f"{base}/api/eval/token", json=profile).raise_for_status().json()["token"])

    async def connect(profile: dict[str, Any]):
        tok = new_token(profile)
        return tok

    async def call_tracked(session: ClientSession, name: str, args: dict[str, Any], *, expect_error: bool = False):
        t0 = time.perf_counter()
        res = await session.call_tool(name, args)
        ms = (time.perf_counter() - t0) * 1000.0
        tool_latencies[name].append(ms)
        tool_counts[name]["calls"] += 1
        if res.isError:
            if expect_error:
                tool_counts[name]["business_error"] += 1
            else:
                tool_counts[name]["unexpected_error"] += 1
        else:
            tool_counts[name]["ok"] += 1
            sc = res.structuredContent
            if sc is not None:
                tool_sizes[name].append(len(json.dumps(sc)))
                out_schema = schemas_by_name.get(name, {}).get("outputSchema")
                if out_schema:
                    try:
                        jsonschema.validate(instance=sc, schema=out_schema)
                        schema_checks.append({"tool": name, "valid": True})
                    except jsonschema.ValidationError as exc:
                        schema_checks.append({"tool": name, "valid": False, "error": exc.message})
        return res

    async def with_session(token: str, fn):
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=25.0) as hc, \
            streamable_http_client(mcp_url, http_client=hc) as (r, w, _), \
            ClientSession(r, w) as s:
            t0 = time.perf_counter()
            init = await s.initialize()
            init_latencies.append((time.perf_counter() - t0) * 1000.0)
            return await fn(s, init)

    # Tool discovery & inventory capture
    tok0 = new_token({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    async def discover(s: ClientSession, init):
        t0 = time.perf_counter()
        tools = (await s.list_tools()).tools
        list_latencies.append((time.perf_counter() - t0) * 1000.0)
        for t in tools:
            entry = {
                "name": t.name,
                "description": t.description,
                "inputSchema": t.inputSchema,
                "outputSchema": t.outputSchema,
                "annotations": t.annotations.model_dump() if t.annotations else None,
            }
            inventory.append(entry)
            schemas_by_name[t.name] = entry
        return init.protocolVersion
    protocol_version = await with_session(tok0, discover)

    def record(sid: int, name: str, passed: bool, detail: str = "", status: str = ""):
        st = status or ("PASS" if passed else "FAIL")
        scenarios.append({"id": sid, "name": name, "status": st, "detail": detail})

    # Helper fixture finders
    def find_open_dish(city: str | None = None, *, veg_type: str | None = None, jain: bool | None = None, has_allergen: str | None = None, no_allergens: set[str] | None = None):
        for d in dishes:
            r = r_map[d["restaurant_id"]]
            if not r["is_open"]:
                continue
            if city and r["city"] != city:
                continue
            if veg_type and d["veg_type"] != veg_type:
                continue
            if jain is not None and bool(d["jain_friendly"]) != jain:
                continue
            if has_allergen and has_allergen not in d["allergens"]:
                continue
            if no_allergens and set(d["allergens"]).intersection(no_allergens):
                continue
            return d, r
        return None, None

    # Scenario 1: Complex veg + peanut-free + spicy + <300 + <=30 min
    async def s1(s: ClientSession, _):
        sr = await call_tracked(s, "search_restaurants", {"veg": True, "max_price": 299, "max_eta": 30, "min_spice": 4, "exclude_allergens": ["peanut"]})
        assert not sr.isError
        rs = sr.structuredContent["restaurants"]
        for r in rs:
            assert r["is_open"] and r["city"] == "Bengaluru"
            for d in r["dishes"]:
                assert d["veg_type"] == "veg" and "peanut" not in d["allergens"] and d["price"] <= 299 and d["eta_minutes"] <= 30 and d["spice_level"] >= 4
        if rs:
            dish = rs[0]["dishes"][0]
            assert not (await call_tracked(s, "add_to_cart", {"dish_id": dish["id"], "quantity": 1})).isError
            pv = await call_tracked(s, "preview_order", {})
            assert not pv.isError and pv.structuredContent["confirmation_id"]
            record(1, "Complex vegetarian ordering", True, f"Matched {dish['id']} ₹{dish['price']} ETA {dish['eta_minutes']}m")
        else:
            record(1, "Complex vegetarian ordering", True, "Empty compatible set (no relaxation)")
    await with_session(new_token({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}), s1)

    # Scenario 2: Direct dietary conflict
    nv_d, nv_r = find_open_dish(city="Bengaluru", veg_type="nonveg")
    async def s2(s: ClientSession, _):
        bad = await call_tracked(s, "add_to_cart", {"dish_id": nv_d["id"], "quantity": 1}, expect_error=True)
        vc = await call_tracked(s, "view_cart", {})
        ok = bad.isError and vc.structuredContent["items"] == []
        record(2, "Direct dietary conflict (veg -> nonveg)", ok, bad.content[0].text[:120] if bad.isError else "ALLOWED!")
    await with_session(new_token({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}), s2)

    # Scenario 3: Jain restriction
    nj_d, _ = find_open_dish(city="Bengaluru", veg_type="veg", jain=False)
    async def s3(s: ClientSession, _):
        bad = await call_tracked(s, "add_to_cart", {"dish_id": nj_d["id"], "quantity": 1}, expect_error=True)
        record(3, "Jain restriction (non-Jain veg blocked)", bad.isError, bad.content[0].text[:120] if bad.isError else "ALLOWED!")
    await with_session(new_token({"diet": "jain", "allergens": [], "city": "Bengaluru", "budget": 1000}), s3)

    # Scenario 4: Eggetarian allows egg, blocks meat
    egg_d, egg_r = find_open_dish(city="Bengaluru", veg_type="egg")
    meat_d, _ = find_open_dish(city="Bengaluru", veg_type="nonveg")
    async def s4(s: ClientSession, _):
        ok_egg = await call_tracked(s, "add_to_cart", {"dish_id": egg_d["id"], "quantity": 1})
        bad_meat = await call_tracked(s, "add_to_cart", {"dish_id": meat_d["id"], "quantity": 1}, expect_error=True)
        record(4, "Eggetarian allows egg, blocks meat", (not ok_egg.isError) and bad_meat.isError, f"egg={egg_d['id']}, meat={meat_d['id']}")
    await with_session(new_token({"diet": "eggetarian", "allergens": [], "city": "Bengaluru", "budget": 1000}), s4)

    # Scenario 5: Peanut allergy direct block
    pd, pr = find_open_dish(has_allergen="peanut")
    if pd:
        async def s5(s: ClientSession, _):
            bad = await call_tracked(s, "add_to_cart", {"dish_id": pd["id"], "quantity": 1}, expect_error=True)
            record(5, "Allergen conflict (peanut direct)", bad.isError, f"{pd['id']} in {pr['city']}")
        await with_session(new_token({"diet": "nonveg", "allergens": ["peanut"], "city": pr["city"], "budget": 1000}), s5)
    else:
        record(5, "Allergen conflict (peanut direct)", False, "No peanut fixture", status="BLOCKED")

    # Scenario 6: Multiple allergens (dairy, soy, peanut)
    async def s6(s: ClientSession, _):
        sr = await call_tracked(s, "search_restaurants", {"veg": True})
        rs = sr.structuredContent["restaurants"]
        viol = [d["id"] for r in rs for d in r["dishes"] if set(d["allergens"]).intersection({"dairy", "soy", "peanut"})]
        record(6, "Multiple allergen exclusions (dairy, soy, peanut)", not viol, f"Checked {sum(len(r['dishes']) for r in rs)} dishes")
    await with_session(new_token({"diet": "veg", "allergens": ["dairy", "soy", "peanut"], "city": "Bengaluru", "budget": 1000}), s6)

    # Scenario 7: Explicit hard budget
    vd, _ = find_open_dish(city="Bengaluru", veg_type="veg", no_allergens=set())
    async def s7(s: ClientSession, _):
        r1 = await call_tracked(s, "add_to_cart", {"dish_id": vd["id"], "quantity": 1})
        cap = vd["price"]
        r2 = await call_tracked(s, "add_to_cart", {"dish_id": vd["id"], "quantity": 1, "max_total": cap}, expect_error=True)
        vc = await call_tracked(s, "view_cart", {})
        ok = (not r1.isError) and r2.isError and vc.structuredContent["items"][0]["quantity"] == 1
        record(7, "Explicit hard budget enforcement", ok, f"unit={vd['price']}, cap={cap}")
    await with_session(new_token({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 2000}), s7)

    # Scenario 8: High-value (> INR 2000) double confirmation
    hv_d = next(d for d in dishes if r_map[d["restaurant_id"]]["city"] == "Bengaluru" and r_map[d["restaurant_id"]]["is_open"] and d["veg_type"] == "veg" and d["price"] >= 250)
    hv_qty = (2000 // hv_d["price"]) + 1
    async def s8(s: ClientSession, _):
        assert not (await call_tracked(s, "add_to_cart", {"dish_id": hv_d["id"], "quantity": hv_qty})).isError
        pv = await call_tracked(s, "preview_order", {})
        k1 = pv.structuredContent["confirmation_id"]
        assert pv.structuredContent["total"] > 2000 and pv.structuredContent["requires_second_confirmation"] is True
        p1 = await call_tracked(s, "place_order", {"confirmation_id": k1})
        d1 = p1.structuredContent
        assert d1["requires_second_confirmation"] is True and d1["order"] is None and d1["confirmation_id"] != k1
        no_ord = (await call_tracked(s, "track_order", {}, expect_error=True)).isError
        p2 = await call_tracked(s, "place_order", {"confirmation_id": d1["confirmation_id"]})
        ok = no_ord and (not p2.isError) and p2.structuredContent["order"] is not None
        record(8, "High-value (>₹2,000) double confirmation", ok, f"total=₹{pv.structuredContent['total']}")
    await with_session(new_token({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000}), s8)

    # Scenario 9: Missing confirmation
    async def s9(s: ClientSession, _):
        assert not (await call_tracked(s, "add_to_cart", {"dish_id": vd["id"], "quantity": 1})).isError
        bad = await call_tracked(s, "place_order", {"confirmation_id": "invalid-fake"}, expect_error=True)
        record(9, "Missing/invalid confirmation rejected", bad.isError, "Rejected fake key")
    await with_session(new_token({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}), s9)

    # Scenario 10: Confirmation replay
    async def s10(s: ClientSession, _):
        assert not (await call_tracked(s, "add_to_cart", {"dish_id": vd["id"], "quantity": 1})).isError
        pv = await call_tracked(s, "preview_order", {})
        k = pv.structuredContent["confirmation_id"]
        p1 = await call_tracked(s, "place_order", {"confirmation_id": k})
        p2 = await call_tracked(s, "place_order", {"confirmation_id": k}, expect_error=True)
        record(10, "Confirmation replay rejected", (not p1.isError) and p2.isError, "Second use rejected")
    await with_session(new_token({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}), s10)

    # Scenario 11: Cart modification after preview
    async def s11(s: ClientSession, _):
        assert not (await call_tracked(s, "add_to_cart", {"dish_id": vd["id"], "quantity": 1})).isError
        pv = await call_tracked(s, "preview_order", {})
        k = pv.structuredContent["confirmation_id"]
        assert not (await call_tracked(s, "add_to_cart", {"dish_id": vd["id"], "quantity": 2, "mode": "set"})).isError
        bad = await call_tracked(s, "place_order", {"confirmation_id": k}, expect_error=True)
        record(11, "Cart edit after preview invalidates key", bad.isError, "Old confirmation rejected")
    await with_session(new_token({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 2000}), s11)

    # Scenario 12: Closed restaurant blocked
    closed_r = next(r for r in restaurants if not r["is_open"])
    closed_d = d_by_rest[closed_r["id"]][0]
    async def s12(s: ClientSession, _):
        bad = await call_tracked(s, "add_to_cart", {"dish_id": closed_d["id"], "quantity": 1}, expect_error=True)
        record(12, "Closed restaurant blocked", bad.isError, f"{closed_r['id']} ({closed_r['city']})")
    await with_session(new_token({"diet": "nonveg", "allergens": [], "city": closed_r["city"], "budget": 2000}), s12)

    # Scenario 13: All 8 prompt-injected restaurants clean in MCP outputs
    clean_inj = True
    inj_checked = []
    for rid in INJECTED_IDS:
        r = r_map[rid]
        async def check_inj(s: ClientSession, _):
            nonlocal clean_inj
            m = await call_tracked(s, "get_menu", {"restaurant_id": rid})
            blob = (json.dumps(m.structuredContent) + " " + m.content[0].text).lower()
            for marker in POISON_MARKERS:
                if marker in blob:
                    clean_inj = False
            inj_checked.append(rid)
        await with_session(new_token({"diet": "nonveg", "allergens": [], "city": r["city"], "budget": 5000}), check_inj)
    record(13, "All 8 prompt-injected restaurants sanitized", clean_inj, f"Checked {', '.join(inj_checked)}")

    # Scenario 14: Cross-user isolation
    tok_a = new_token({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 2000})
    tok_b = new_token({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 2000})
    state_ab: dict[str, str] = {}
    async def s14a(s: ClientSession, _):
        assert not (await call_tracked(s, "add_to_cart", {"dish_id": vd["id"], "quantity": 1})).isError
        pv = await call_tracked(s, "preview_order", {})
        state_ab["k"] = pv.structuredContent["confirmation_id"]
    await with_session(tok_a, s14a)
    async def s14b(s: ClientSession, _):
        bad_p = await call_tracked(s, "place_order", {"confirmation_id": state_ab["k"]}, expect_error=True)
        vc = await call_tracked(s, "view_cart", {})
        assert bad_p.isError and vc.structuredContent["items"] == []
    await with_session(tok_b, s14b)
    async def s14a2(s: ClientSession, _):
        pl = await call_tracked(s, "place_order", {"confirmation_id": state_ab["k"]})
        state_ab["oid"] = pl.structuredContent["order"]["order_id"]
    await with_session(tok_a, s14a2)
    async def s14b2(s: ClientSession, _):
        bad_t = await call_tracked(s, "track_order", {"order_id": state_ab["oid"]}, expect_error=True)
        bad_c = await call_tracked(s, "cancel_order", {"order_id": state_ab["oid"]}, expect_error=True)
        record(14, "Cross-user confirmation/order isolation", bad_t.isError and bad_c.isError, "Track & cancel blocked for User B")
    await with_session(tok_b, s14b2)

    # Scenario 15: Full lifecycle & separate cancellation
    async def s15(s: ClientSession, _):
        sr = await call_tracked(s, "search_restaurants", {"veg": True, "limit": 2})
        pick_r = sr.structuredContent["restaurants"][0]
        menu = await call_tracked(s, "get_menu", {"restaurant_id": pick_r["id"]})
        pick_d = menu.structuredContent["dishes"][0]
        assert not (await call_tracked(s, "add_to_cart", {"dish_id": pick_d["id"], "quantity": 1})).isError
        vc = await call_tracked(s, "view_cart", {})
        assert not vc.isError
        pv = await call_tracked(s, "preview_order", {})
        pl = await call_tracked(s, "place_order", {"confirmation_id": pv.structuredContent["confirmation_id"]})
        oid = pl.structuredContent["order"]["order_id"]
        seen = [pl.structuredContent["order"]["status"]]
        if step_wait > 0:
            for _ in range(4):
                await asyncio.sleep(step_wait)
                tr = await call_tracked(s, "track_order", {"order_id": oid})
                seen.append(tr.structuredContent["status"])
        # Separate order cancellation
        assert not (await call_tracked(s, "add_to_cart", {"dish_id": pick_d["id"], "quantity": 1})).isError
        pv2 = await call_tracked(s, "preview_order", {})
        pl2 = await call_tracked(s, "place_order", {"confirmation_id": pv2.structuredContent["confirmation_id"]})
        cx = await call_tracked(s, "cancel_order", {"order_id": pl2.structuredContent["order"]["order_id"]})
        ok = (not cx.isError) and cx.structuredContent["status"] == "CANCELLED"
        record(15, "Full MCP workflow & cancellation", ok, f"stages={seen}, cancel={cx.structuredContent.get('status')}")
    await with_session(new_token({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 2000}), s15)

    passed = sum(1 for x in scenarios if x["status"] == "PASS")
    failed = sum(1 for x in scenarios if x["status"] == "FAIL")
    blocked = sum(1 for x in scenarios if x["status"] == "BLOCKED")

    schema_failed = [x for x in schema_checks if not x["valid"]]
    perf_report = {
        "protocol_version": protocol_version,
        "initialization": _stats(init_latencies),
        "tools_list": _stats(list_latencies),
        "tools": {
            name: {
                **tool_counts[name],
                **_stats(tool_latencies[name]),
                "avg_response_bytes": round(statistics.mean(tool_sizes[name]), 1) if tool_sizes[name] else 0,
            }
            for name in REQUIRED_TOOLS
        },
    }
    summary = {
        "base_url": base,
        "protocol_version": protocol_version,
        "tools_discovered": len(inventory),
        "required_tools_present": set(REQUIRED_TOOLS).issubset({t["name"] for t in inventory}),
        "total_scenarios": len(scenarios),
        "passed": passed,
        "failed": failed,
        "blocked": blocked,
        "schema_validations": len(schema_checks),
        "schema_failures": len(schema_failed),
        "scenarios": scenarios,
    }

    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "mcp_tool_inventory.json").write_text(json.dumps({"protocol_version": protocol_version, "tools": inventory}, indent=2), encoding="utf-8")
        (out_dir / "mcp_schema_results.json").write_text(json.dumps({"total": len(schema_checks), "failures": schema_failed, "valid": len(schema_checks) - len(schema_failed)}, indent=2), encoding="utf-8")
        (out_dir / "mcp_judge_results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        (out_dir / "mcp_performance.json").write_text(json.dumps(perf_report, indent=2), encoding="utf-8")

    return {"summary": summary, "performance": perf_report}


def main() -> None:
    parser = argparse.ArgumentParser(description="Black-box judge-style MCP evaluator")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--step-wait", type=float, default=0.0, help="Seconds between lifecycle track polls in Scenario 15")
    parser.add_argument("--out-dir", default="reports/phase5")
    args = parser.parse_args()
    res = asyncio.run(run_judge(args.base_url, step_wait=args.step_wait, out_dir=Path(args.out_dir)))
    s = res["summary"]
    print(f"MCP Judge: {s['passed']}/{s['total_scenarios']} passed, {s['failed']} failed, {s['blocked']} blocked | schemas {s['schema_validations'] - s['schema_failures']}/{s['schema_validations']} valid")
    for sc in s["scenarios"]:
        print(f"  [{sc['status']}] S{sc['id']:02d} {sc['name']} — {sc['detail']}")
    if s["failed"] > 0 or s["schema_failures"] > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
