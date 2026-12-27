"""Time-of-day and live weather suggestions (Bonus feature).

Uses Open-Meteo (free, no API key required) with 30-minute per-city caching
and graceful offline fallback when WEATHER_ENABLED=0 or network is unreachable.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta, timezone

import httpx

from config import get_settings

logger = logging.getLogger("twiggy.weather")

from datetime import datetime, timedelta, timezone
try:
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    IST = timezone(timedelta(hours=5, minutes=30))

WEATHER_TTL_SECONDS = 900
_cache: dict[str, tuple[float, dict]] = {}

WMO_LABELS = {
    0: "clear skies",
    1: "mostly clear",
    2: "partly cloudy",
    3: "cloudy",
    45: "foggy",
    48: "misty",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    61: "light rain",
    63: "rainy",
    65: "heavy rain",
    80: "rain showers",
    81: "showers",
    82: "heavy showers",
    95: "thunderstorms",
}


def meal_period(now: datetime | None = None) -> tuple[str, str]:
    dt = (now or datetime.now(IST)).astimezone(IST)
    h = dt.hour
    if 5 <= h < 11:
        return "breakfast", "Good morning! Light, quick breakfast picks"
    if 11 <= h < 16:
        return "lunch", "Lunchtime picks to keep you going"
    if 16 <= h < 19:
        return "snacks", "Evening snack cravings"
    if 19 <= h < 23:
        return "dinner", "Dinner favourites ready to deliver"
    return "late-night", "Late-night bites from open kitchens"


async def fetch_weather(city: str, lat: float, lng: float) -> dict | None:
    if not get_settings().weather_enabled:
        return None
    cached = _cache.get(city)
    now = time.time()
    if cached and cached[0] > now:
        return {**cached[1], "source": "cached"}
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=3.5) as client:
                r = await client.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": lat,
                        "longitude": lng,
                        "current": "temperature_2m,precipitation,weather_code",
                    },
                )
                r.raise_for_status()
                body = r.json()
                cur = body.get("current") if isinstance(body, dict) else None
                if not isinstance(cur, dict):
                    return None
                code = int(cur.get("weather_code", 0))
                temp = cur.get("temperature_2m")
                precip = float(cur.get("precipitation", 0) or 0)
                info = {
                    "temp_c": round(float(temp), 1) if temp is not None else None,
                    "weather_code": code,
                    "condition": WMO_LABELS.get(code, "pleasant weather"),
                    "is_rainy": precip > 0.1 or code in (51, 53, 55, 61, 63, 65, 80, 81, 82, 95),
                    "source": "live",
                }
                _cache[city] = (now + WEATHER_TTL_SECONDS, info)
                return info
        except Exception as exc:
            if attempt == 1:
                logger.warning("Weather lookup failed for %s: %s", city, type(exc).__name__)
    return None


def suggest_dishes(
    profile: dict,
    restaurants: dict[str, dict],
    dishes: dict[str, dict],
    weather: dict | None,
    eligible_fn,
    dish_fn,
    limit: int = 4,
) -> dict:
    period, base_headline = meal_period()
    if weather and weather.get("is_rainy"):
        mood = "warm & spicy"
        headline = f"{weather['condition'].title()} ({weather['temp_c']}°C) · warm, comforting {period} picks"
        keywords = ("biryani", "curry", "soup", "bhaji", "dosa", "masala", "roll", "noodles", "vada", "paratha")
        spice_pref = lambda d: d["spice_level"] >= 3
    elif weather and weather.get("temp_c") is not None and weather["temp_c"] >= 32:
        mood = "cool & light"
        headline = f"Warm {period} ({weather['temp_c']}°C) · light, refreshing picks"
        keywords = ("salad", "chaat", "idli", "upma", "rice", "custard", "rasmalai", "khichdi")
        spice_pref = lambda d: d["spice_level"] <= 2
    elif period == "breakfast":
        mood = "morning classic"
        headline = base_headline
        keywords = ("idli", "dosa", "upma", "vada", "paratha", "poha")
        spice_pref = lambda d: d["spice_level"] <= 3
    elif period == "snacks":
        mood = "snack time"
        headline = base_headline
        keywords = ("chaat", "puri", "vada", "dabeli", "roll", "bhaji", "chikki", "brownie")
        spice_pref = lambda d: True
    elif period == "lunch":
        mood = "filling lunch"
        headline = base_headline
        keywords = ("thali", "biryani", "rice", "bowl", "dal", "paneer", "khichdi")
        spice_pref = lambda d: True
    else:
        mood = "comfort"
        headline = base_headline
        keywords = ("biryani", "paneer", "chicken", "dal", "dosa", "noodles", "fried rice", "paratha")
        spice_pref = lambda d: True

    candidates = []
    for d in dishes.values():
        if not eligible_fn(profile, d):
            continue
        item = dish_fn(profile, d)
        name_l = d["name"].lower()
        kw_match = any(k in name_l for k in keywords)
        within_budget = item.price <= profile["budget"]
        score = (
            (3 if within_budget else 0)
            + (2 if kw_match else 0)
            + (1 if spice_pref(d) else 0)
            + item.rating * 0.4
            - item.eta_minutes * 0.02
        )
        candidates.append((score, item, restaurants[d["restaurant_id"]]["name"]))

    candidates.sort(key=lambda x: -x[0])
    picked = []
    seen_rests = set()
    for _, item, rname in candidates:
        if item.restaurant_id in seen_rests and len(candidates) > limit * 2:
            continue
        seen_rests.add(item.restaurant_id)
        picked.append(
            {
                "id": item.id,
                "name": item.name,
                "restaurant_id": item.restaurant_id,
                "restaurant_name": rname,
                "price": item.price,
                "eta_minutes": item.eta_minutes,
                "spice_level": item.spice_level,
                "rating": item.rating,
                "veg_type": item.veg_type,
            }
        )
        if len(picked) >= limit:
            break

    return {
        "period": period,
        "mood": mood,
        "headline": headline,
        "weather": weather,
        "weather_source": weather.get("source", "live") if weather else "time_only",
        "suggestions": picked,
    }
