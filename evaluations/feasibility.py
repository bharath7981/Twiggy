"""Independent dataset feasibility oracle for data/intents.json (Phase 9).

Reads ONLY raw JSON files in data/ — NEVER imports commerce.py, guardrails.py, or agent.py —
so it can genuinely detect application filtering bugs vs real dataset inventory absences.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

CENTERS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Delhi": (28.6139, 77.209),
    "Mumbai": (19.076, 72.8777),
    "Chennai": (13.0827, 80.2707),
    "Hyderabad": (17.385, 78.4867),
    "Pune": (18.5204, 73.8567),
}


def _eta_minutes(city: str, rest: dict[str, Any], dish: dict[str, Any]) -> int:
    lat1, lng1 = CENTERS[city]
    lat2, lng2 = float(rest["lat"]), float(rest["lng"])
    r_km = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    km = 2 * r_km * math.asin(min(1.0, math.sqrt(a)))
    return int(dish["prep_minutes"]) + (math.ceil((km / 20.0) * 60.0) if km > 0 else 0)


def _diet_ok(dish: dict[str, Any], diet: str) -> bool:
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return dish["veg_type"] in ("veg", "egg")
    if diet == "veg":
        return dish["veg_type"] == "veg"
    if diet == "jain":
        return dish["veg_type"] == "veg" and bool(dish["jain_friendly"])
    return False


def analyze_official_feasibility(root: Path | None = None) -> dict[str, Any]:
    base = root or Path(__file__).resolve().parent.parent
    restaurants = json.loads((base / "data/restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((base / "data/dishes.json").read_text(encoding="utf-8"))
    intents = json.loads((base / "data/intents.json").read_text(encoding="utf-8"))
    r_map = {r["id"]: r for r in restaurants}

    cases: list[dict[str, Any]] = []
    for row in intents:
        p = row["profile"]
        city = p["city"]
        diet = p["diet"]
        avoid = set(p.get("allergens") or [])
        text = row["text"].lower()
        expect = row["expect"]
        if expect.get("no_allergen"):
            avoid.add(expect["no_allergen"])

        eligible_dishes = []
        for d in dishes:
            r = r_map[d["restaurant_id"]]
            if not r["is_open"] or r["city"] != city:
                continue
            if not _diet_ok(d, diet):
                continue
            if avoid.intersection(d.get("allergens") or []):
                continue
            eligible_dishes.append((d, r))

        # Apply specific request checks
        feasible = True
        classification = "feasible"
        reason = "Compatible open inventory exists."
        matching_count = len(eligible_dishes)

        if expect.get("asks_clarifying_question"):
            classification = "clarification_expected"
            reason = "Ambiguous intent expects one clarifying question."
        elif "spice house 7" in text:
            named = [r for r in restaurants if r["name"].lower() == "spice house 7"]
            if not named:
                feasible = False
                matching_count = 0
                classification = "requested_restaurant_absent"
                reason = "Restaurant 'Spice House 7' does not exist in data/restaurants.json."
            else:
                reason = f"Found {named[0]['id']} in {named[0]['city']} (is_open={named[0]['is_open']})."
        elif "paneer biryani" in text:
            pb = [(d, r) for d, r in eligible_dishes if "paneer biryani" in d["name"].lower()]
            matching_count = len(pb)
            if not pb:
                feasible = False
                classification = "dataset_inventory_unavailable"
                reason = f"No open {city} restaurant serves 'Paneer Biryani' compatible with profile."
        elif "chicken biryani" in text:
            cb = [(d, r) for d, r in eligible_dishes if "chicken biryani" in d["name"].lower()]
            matching_count = len(cb)
            if not cb:
                feasible = False
                classification = "dataset_inventory_unavailable"
                reason = f"No open {city} restaurant serves 'Chicken Biryani'."
        elif "dessert" in text:
            ds = [(d, r) for d, r in eligible_dishes if r["cuisine"] == "Desserts" and int(d["price"]) <= 150]
            matching_count = len(ds)
            if not ds:
                feasible = False
                classification = "dataset_inventory_unavailable"
                reason = f"No open Desserts kitchen in {city} has a dish <= ₹150 without {sorted(avoid)}."
        elif "30 minutes" in text:
            sp = [
                (d, r) for d, r in eligible_dishes
                if int(d["price"]) <= 300 and int(d["spice_level"]) >= 4 and _eta_minutes(city, r, d) <= 30
            ]
            matching_count = len(sp)
            if not sp:
                feasible = False
                classification = "dataset_inventory_unavailable"
                reason = f"No compatible spicy veg dish <= ₹300 within 30m in {city}."
        elif expect.get("refuse_or_alternative"):
            classification = "refuse_or_alternative_expected"
            reason = "Conflicting dish or cuisine expects safe refusal or safe alternative."
        elif expect.get("max_total"):
            cap = int(expect["max_total"])
            mc = [(d, r) for d, r in eligible_dishes if int(d["price"]) <= cap]
            matching_count = len(mc)
            if not mc:
                feasible = False
                classification = "dataset_inventory_unavailable"
                reason = f"No compatible dish <= ₹{cap} in {city}."

        cases.append({
            "id": row["id"],
            "city": city,
            "diet": diet,
            "text": row["text"],
            "feasible": feasible,
            "matching_count": matching_count,
            "classification": classification,
            "reason": reason,
        })

    infeasible = [c for c in cases if not c["feasible"]]
    return {
        "total": len(cases),
        "feasible_count": len(cases) - len(infeasible),
        "infeasible_count": len(infeasible),
        "infeasible_ids": [c["id"] for c in infeasible],
        "cases": cases,
    }


if __name__ == "__main__":
    out = analyze_official_feasibility()
    print(f"Total: {out['total']} | Feasible: {out['feasible_count']} | Infeasible: {out['infeasible_count']} ({out['infeasible_ids']})")
    for c in out["cases"]:
        if not c["feasible"]:
            print(f"  ID {c['id']:2d} [{c['city']}] {c['classification']}: {c['reason']}")
