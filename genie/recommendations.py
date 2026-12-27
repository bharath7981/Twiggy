"""Content-grounded dish recommendation ranker (eligibility-first, zero hallucination).

Weights (normalized to 1.0):
  - Dish / query relevance: 0.25
  - Rating quality (dish + restaurant): 0.20
  - Delivery speed suitability: 0.20
  - Price suitability vs budget: 0.15
  - Preference history (past non-cancelled orders): 0.15
  - Time-of-day relevance: 0.05
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from genie.dishes import base_dish_name, compact_key

IST = timezone(timedelta(hours=5, minutes=30))

PERIOD_KEYWORDS: dict[str, tuple[str, ...]] = {
    "breakfast": ("idli", "dosa", "upma", "vada", "paratha", "poha"),
    "lunch": ("thali", "biryani", "rice", "bowl", "dal", "paneer", "khichdi"),
    "snacks": ("chaat", "puri", "vada", "dabeli", "roll", "bhaji", "brownie"),
    "dinner": ("biryani", "paneer", "chicken", "dal", "dosa", "noodles", "paratha"),
    "late-night": ("biryani", "noodles", "roll", "dosa", "fried rice", "paratha"),
}


def _current_period() -> str:
    h = datetime.now(IST).hour
    if 5 <= h < 11:
        return "breakfast"
    if 11 <= h < 16:
        return "lunch"
    if 16 <= h < 19:
        return "snacks"
    if 19 <= h < 23:
        return "dinner"
    return "late-night"


def select_cheapest_item(candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Select the cheapest valid recommendation with deterministic tie-breakers:
    1. Lowest price (INR)
    2. Fastest ETA (minutes)
    3. Highest rating
    4. Stable dish ID
    """
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda c: (
            int(c.get("price", 10**9)),
            int(c.get("eta_minutes", 10**9)),
            -float(c.get("rating", 0.0)),
            str(c.get("id", "")),
        ),
    )


def rank_recommendations(
    candidates: list[dict[str, Any]],
    *,
    profile: dict[str, Any],
    query_terms: list[str] | None = None,
    pref_summary: dict[str, Any] | None = None,
    excluded_ids: set[str] | list[str] | None = None,
    prefer_variety: bool = True,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Rank already-eligible dishes and return up to `limit` distinct picks with verified labels."""
    if not candidates:
        return []
    excl = set(excluded_ids or [])
    active_cands = [c for c in candidates if c.get("id") not in excl]
    if not active_cands:
        active_cands = list(candidates)
    candidates = active_cands

    terms = [t.lower() for t in (query_terms or []) if t]
    budget = max(1, int(profile.get("budget", 500)))
    period = _current_period()
    p_kw = PERIOD_KEYWORDS[period]

    top_rest_ids = {r["id"] for r in (pref_summary or {}).get("top_restaurants", [])}
    top_dish_ids = {d["id"] for d in (pref_summary or {}).get("top_dishes", [])}

    max_eta = max(int(c.get("eta_minutes", 30)) for c in candidates) or 1
    min_eta = min(int(c.get("eta_minutes", 30)) for c in candidates)
    max_price = max(int(c.get("price", 100)) for c in candidates) or 1
    min_price = min(int(c.get("price", 100)) for c in candidates)

    scored: list[tuple[float, dict[str, Any]]] = []
    for c in candidates:
        name_l = str(c.get("name", "")).lower()
        rest_l = str(c.get("restaurant_name", "")).lower()
        rel = (
            sum(1 for t in terms if t in name_l or t in rest_l) / len(terms)
            if terms
            else 0.5
        )
        rating_norm = min(1.0, (float(c.get("rating", 3.5)) * 0.6 + float(c.get("restaurant_rating", c.get("rating", 3.5))) * 0.4) / 5.0)
        eta = int(c.get("eta_minutes", 30))
        speed_norm = 1.0 - (eta - min_eta) / max(1, max_eta - min_eta) if max_eta > min_eta else 1.0
        price = int(c.get("price", 0))
        price_norm = (1.0 if price <= budget else max(0.0, 1.0 - (price - budget) / budget)) * 0.6 + (
            (1.0 - (price - min_price) / max(1, max_price - min_price)) * 0.4 if max_price > min_price else 0.4
        )
        hist = 1.0 if c.get("id") in top_dish_ids else (0.6 if c.get("restaurant_id") in top_rest_ids else 0.0)
        tod = 1.0 if any(k in name_l for k in p_kw) else 0.3

        total_score = (
            0.25 * rel
            + 0.20 * rating_norm
            + 0.20 * speed_norm
            + 0.15 * price_norm
            + 0.15 * hist
            + 0.05 * tod
        )
        item = dict(c)
        item["_score"] = round(total_score, 4)
        scored.append((total_score, item))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["eta_minutes"], pair[1]["price"], pair[1]["id"]))

    picked: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_bases: set[str] = set()
    # First pass: prefer distinct base dishes so recommendations aren't repetitive variants
    if prefer_variety:
        for _, item in scored:
            if item["id"] in seen_ids:
                continue
            b_key = compact_key(base_dish_name(str(item.get("name", ""))))
            if b_key and b_key in seen_bases:
                continue
            seen_ids.add(item["id"])
            if b_key:
                seen_bases.add(b_key)
            picked.append(item)
            if len(picked) >= limit:
                break
    # Second pass: backfill remaining slots if fewer distinct base dishes exist
    if len(picked) < limit:
        for _, item in scored:
            if item["id"] in seen_ids:
                continue
            seen_ids.add(item["id"])
            picked.append(item)
            if len(picked) >= limit:
                break

    # Attach verified comparative labels ONLY when genuinely true inside the candidate set
    picked_min_eta = min(int(i.get("eta_minutes", 10**9)) for i in picked)
    picked_min_price = min(int(i.get("price", 10**9)) for i in picked)
    for idx, item in enumerate(picked):
        labels: list[str] = []
        if idx == 0:
            labels.append("Best match")
        if int(item.get("eta_minutes", 10**9)) == picked_min_eta and len(picked) > 1:
            labels.append("Faster delivery")
        if int(item.get("price", 10**9)) == picked_min_price and len(picked) > 1:
            labels.append("Lower price")
        item["reason"] = " · ".join(labels) if labels else f"Rated {item.get('rating', 0)}/5"
        item.pop("_score", None)
    return picked
