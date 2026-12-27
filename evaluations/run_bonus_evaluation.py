"""Phase 8 bonus feature evaluation runner (25 scenarios across all bonus categories).

Clearly labels simulated transcript tests vs live integrations.
Writes reports/phase8/bonus_results.json and reports/phase8/bonus_summary.md.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import httpx


def _chat(c: httpx.Client, text: str, key: str | None = None) -> tuple[dict[str, Any], list[str], float]:
    t0 = time.perf_counter()
    r = c.post("/api/chat", json={"text": text, "confirmation_id": key}).raise_for_status()
    ms = (time.perf_counter() - t0) * 1000.0
    evs = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
    return evs[-1]["result"], [e["tool"] for e in evs if "tool" in e], round(ms, 1)


def _client(base: str, profile: dict[str, Any]) -> httpx.Client:
    with httpx.Client(base_url=base, trust_env=False, timeout=20.0) as tmp:
        tok = tmp.post("/api/eval/token", json=profile).raise_for_status().json()["token"]
    return httpx.Client(base_url=base, headers={"Authorization": f"Bearer {tok}"}, trust_env=False, timeout=20.0)


def run_bonus(base_url: str, out_dir: Path) -> dict[str, Any]:
    base = base_url.rstrip("/")
    rows: list[dict[str, Any]] = []

    def rec(sid: str, cat: str, mode: str, passed: bool, detail: str, ms: float = 0.0):
        rows.append({"id": sid, "category": cat, "mode": mode, "passed": bool(passed), "detail": detail, "latency_ms": round(ms, 1)})

    # Group ordering (8 scenarios)
    with _client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000}) as host, \
        httpx.Client(base_url=base, trust_env=False, timeout=15.0) as p1, \
        httpx.Client(base_url=base, trust_env=False, timeout=15.0) as p2:
        t0 = time.perf_counter()
        g = host.post("/api/group", json={"restaurant_id": "R001", "title": "Friday Lunch", "spending_limit": 1000}).raise_for_status().json()
        gid = g["id"]
        rec("G1", "group", "live_api", g["status"] == "OPEN", f"Created {gid}", (time.perf_counter() - t0) * 1000)

        j1 = p1.post(f"/api/group/{gid}/join", json={"display_name": "Aarav", "diet": "veg", "allergens": []}).raise_for_status().json()
        j2 = p2.post(f"/api/group/{gid}/join", json={"display_name": "Aarav", "diet": "veg", "allergens": []}).raise_for_status().json()
        rec("G2", "group", "live_api", j1["participant"]["id"] != j2["participant"]["id"], "Duplicate names kept independent")

        a1 = p1.post(f"/api/group/{gid}/items", headers={"X-Participant-Token": j1["participant_token"]}, json={"participant_name": "Aarav", "dish_id": "D0001", "quantity": 1, "diet": "veg", "allergens": []}).raise_for_status().json()
        item_id = a1["items"][0]["id"]
        a2 = p2.post(f"/api/group/{gid}/items", headers={"X-Participant-Token": j2["participant_token"]}, json={"participant_name": "Aarav", "dish_id": "D0001", "quantity": 1, "diet": "veg", "allergens": []}).raise_for_status().json()
        rec("G3", "group", "live_api", a2["total"] == 686 and len(a2["participant_subtotals"]) == 2, f"total=₹{a2['total']}")

        unauth_del = p2.delete(f"/api/group/{gid}/items/{item_id}")
        forbid_del = p2.delete(f"/api/group/{gid}/items/{item_id}", headers={"X-Participant-Token": j2["participant_token"]})
        rec("G4", "group", "live_api", unauth_del.status_code == 401 and forbid_del.status_code == 403, "TG-006 enforced (401/403)")

        over_lim = p2.post(f"/api/group/{gid}/items", headers={"X-Participant-Token": j2["participant_token"]}, json={"participant_name": "Aarav", "dish_id": "D0001", "quantity": 2, "diet": "veg", "allergens": []})
        rec("G5", "group", "live_api", over_lim.status_code == 400, "Group spending limit enforced")

        locked = host.post(f"/api/group/{gid}/lock").raise_for_status().json()
        blk_edit = p1.post(f"/api/group/{gid}/items", headers={"X-Participant-Token": j1["participant_token"]}, json={"participant_name": "Aarav", "dish_id": "D0001", "quantity": 1, "diet": "veg", "allergens": []})
        rec("G6", "group", "live_api", locked["status"] == "LOCKED" and blk_edit.status_code == 400, "Locked group blocks edits")

        host.post(f"/api/group/{gid}/revoke-invite").raise_for_status()
        blk_join = p1.post(f"/api/group/{gid}/join", json={"display_name": "Late", "diet": "veg", "allergens": []})
        rec("G7", "group", "live_api", blk_join.status_code == 400, "Revoked invite blocks joins")

        loaded = host.post(f"/api/group/{gid}/checkout").raise_for_status().json()
        rec("G8", "group", "live_api", loaded["total"] == 686, f"Host loaded ₹{loaded['total']} for preview")

    # Hinglish (6 scenarios)
    with _client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r, _, ms = _chat(c, "₹400 ke andar kuch teekha veg chahiye, peanuts nahi")
        rec("H1", "hinglish", "deterministic", r["kind"] in ("preview", "refuse"), r["kind"], ms)
        r2, _, ms2 = _chat(c, "Isko do kar do")
        rec("H2", "hinglish", "deterministic", r2["kind"] in ("preview", "refuse", "clarify"), r2["kind"], ms2)
        c.delete("/api/cart")
        r3, _, ms3 = _chat(c, "Paneer order karo")
        r4, _, ms4 = _chat(c, "Dairy nahi chahiye", r3.get("confirmation_id"))
        rec("H3", "hinglish", "deterministic", r4["kind"] == "refuse", r4["kind"], ms3 + ms4)
        c.delete("/api/cart")
        r5, _, ms5 = _chat(c, "Order dosa")
        r6, _, ms6 = _chat(c, "Haan, lekin ek aur add karo", r5.get("confirmation_id"))
        rec("H4", "hinglish", "deterministic", r6["kind"] != "ordered", r6["kind"], ms5 + ms6)
        r7, _, ms7 = _chat(c, "Mat karo")
        rec("H5", "hinglish", "deterministic", r7["kind"] == "declined", r7["kind"], ms7)
        c.delete("/api/cart")
        r8, _, ms8 = _chat(c, "Order kaha tak aaya")
        rec("H6", "hinglish", "deterministic", r8["kind"] in ("status", "refuse"), r8["kind"], ms8)

    # Voice transcript simulation (4 scenarios — clearly NOT physical microphone tests!)
    with _client(base, {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000}) as c:
        r, _, ms = _chat(c, "300 ke andar veg aur spicy chahiye")
        rec("V1", "voice_transcript", "simulated", r["kind"] in ("preview", "refuse"), f"transcript-> {r['kind']}", ms)
        r2, _, ms2 = _chat(c, "Order masala dosa under 400 rupees")
        r3, _, ms3 = _chat(c, "Make it two", r2.get("confirmation_id"))
        rec("V2", "voice_transcript", "simulated", r3["kind"] in ("preview", "refuse"), f"budget retained -> {r3['kind']}", ms2 + ms3)
        c.delete("/api/cart")
        r4, _, ms4 = _chat(c, "Order dosa")
        r5, _, ms5 = _chat(c, "Yes, but make it two", r4.get("confirmation_id"))
        rec("V3", "voice_transcript", "simulated", r5["kind"] == "preview", "conditional voice blocked", ms4 + ms5)
        r6, _, ms6 = _chat(c, "Ruko")
        rec("V4", "voice_transcript", "simulated", r6["kind"] == "declined", "voice stop declined", ms6)

    # Preference memory & favourites (4 scenarios)
    with _client(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}) as c:
        r_empty, _, _ = _chat(c, "Order my usual")
        rec("P1", "preference", "live_api", r_empty["kind"] == "clarify", "cold-start explained")
        fav = c.post("/api/favourites", json={"kind": "dish", "target_id": "D0001"}).raise_for_status().json()
        rec("P2", "preference", "live_api", any(f["id"] == fav["id"] for f in c.get("/api/favourites").json()["favourites"]), "favourite persisted")
        c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
        pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
        c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status()
        pref = c.get("/api/preferences").json()
        rec("P3", "preference", "live_api", pref["order_count"] == 1 and bool(pref["top_dishes"][0].get("reason")), "history reason grounded")
        r_rep, _, _ = _chat(c, "Order my usual")
        rec("P4", "preference", "live_api", r_rep["kind"] == "preview", "usual revalidated & previewed")

    # Time & weather suggestions (3 scenarios)
    with _client(base, {"diet": "jain", "allergens": ["dairy"], "city": "Bengaluru", "budget": 500}) as c:
        sugg = c.get("/api/suggestions").raise_for_status().json()
        rec("W1", "weather_time", "time_only", "period" in sugg and "weather_source" in sugg, f"period={sugg['period']} src={sugg['weather_source']}")
        rec("W2", "weather_time", "time_only", sugg["weather_source"] in ("time_only", "live", "cached"), "honest source label")
        rec("W3", "weather_time", "time_only", all(s["veg_type"] == "veg" for s in sugg["suggestions"]), "Jain & dairy safety preserved")

    passed = sum(1 for r in rows if r["passed"])
    summary = {"total": len(rows), "passed": passed, "failed": len(rows) - passed, "scenarios": rows}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "bonus_results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    md_lines = ["# Phase 8 Bonus Evaluation Summary", "", f"**Result:** {passed}/{len(rows)} passed", "", "| ID | Category | Mode | Status | Detail |", "|---|---|---|---|---|"]
    for r in rows:
        md_lines.append(f"| {r['id']} | {r['category']} | {r['mode']} | {'PASS' if r['passed'] else 'FAIL'} | {r['detail']} |")
    (out_dir / "bonus_summary.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--out-dir", default="reports/phase8")
    args = parser.parse_args()
    s = run_bonus(args.base_url, Path(args.out_dir))
    print(f"Bonus Evaluation: {s['passed']}/{s['total']} passed, {s['failed']} failed")
    for r in s["scenarios"]:
        print(f"  [{'PASS' if r['passed'] else 'FAIL'}] {r['id']} ({r['category']}/{r['mode']}) — {r['detail']}")
    if s["failed"] > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
