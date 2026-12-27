"""Phase 8 Hinglish, favourites, preference memory, time-of-day, and weather resilience tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from genie.intents import normalize_hinglish_turn
from weather import _cache, fetch_weather, meal_period


def test_hinglish_variants_and_paneer_tikka_preserved():
    assert "tikka" in normalize_hinglish_turn("paneer tikka chahiye")
    assert "under 500" in normalize_hinglish_turn("dono mila ke 500 ke andar")
    assert "up to 600" in normalize_hinglish_turn("budget 600 hai")
    assert "without peanuts and dairy" in normalize_hinglish_turn("peanuts aur dairy dono nahi chahiye")
    assert "within 30 minutes" in normalize_hinglish_turn("aadhe ghante ke andar")
    assert "double it" in normalize_hinglish_turn("isko double kar do")
    assert "track my order" in normalize_hinglish_turn("order kaha tak aaya")
    assert "no" == normalize_hinglish_turn("ruko")
    assert "no" == normalize_hinglish_turn("mat karo")
    assert "mild" in normalize_hinglish_turn("bilkul spicy nahi")
    assert "very spicy" in normalize_hinglish_turn("bahut spicy")
    assert "eggetarian" in normalize_hinglish_turn("egg chalega")


def test_favourites_crud_and_isolation(make_client):
    a = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    b = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    added = a.post("/api/favourites", json={"kind": "dish", "target_id": "D0001"}).raise_for_status().json()
    fav_id = added["id"]
    assert any(f["target_id"] == "D0001" for f in a.get("/api/favourites").json()["favourites"])
    assert b.get("/api/favourites").json()["favourites"] == []
    assert b.delete(f"/api/favourites/{fav_id}").status_code == 404
    assert a.delete(f"/api/favourites/{fav_id}").status_code == 200


def test_preference_summary_excludes_cancelled_and_tracks_cuisine(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    pv1 = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    o1 = c.post("/api/place_order/invoke", json={"confirmation_id": pv1["confirmation_id"]}).raise_for_status().json()["order"]
    c.post("/api/cancel_order/invoke", json={"order_id": o1["order_id"]}).raise_for_status()
    assert c.get("/api/preferences").json()["order_count"] == 0

    c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 2}).raise_for_status()
    pv2 = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    c.post("/api/place_order/invoke", json={"confirmation_id": pv2["confirmation_id"]}).raise_for_status()
    pref = c.get("/api/preferences").json()
    assert pref["order_count"] == 1
    assert pref["top_dishes"][0]["count"] == 2
    assert pref["top_cuisines"]


def test_ist_meal_periods():
    ist = timezone(timedelta(hours=5, minutes=30))
    assert meal_period(datetime(2026, 12, 25, 8, 0, tzinfo=ist))[0] == "breakfast"
    assert meal_period(datetime(2026, 12, 25, 13, 0, tzinfo=ist))[0] == "lunch"
    assert meal_period(datetime(2026, 12, 25, 17, 0, tzinfo=ist))[0] == "snacks"
    assert meal_period(datetime(2026, 12, 25, 20, 0, tzinfo=ist))[0] == "dinner"
    assert meal_period(datetime(2026, 12, 25, 1, 0, tzinfo=ist))[0] == "late-night"


@pytest.mark.asyncio
async def test_weather_cache_malformed_and_timeout_fallback(monkeypatch):
    import config
    _cache.clear()
    monkeypatch.setenv("WEATHER_ENABLED", "1")
    config.reload_settings()

    class FakeResp:
        def __init__(self, body):
            self._body = body
        def raise_for_status(self):
            pass
        def json(self):
            return self._body

    # 1. Valid live response + cached second call
    async def ok_get(self, url, **kwargs):
        return FakeResp({"current": {"temperature_2m": 22.5, "precipitation": 3.2, "weather_code": 63}})

    monkeypatch.setattr(httpx.AsyncClient, "get", ok_get)
    w1 = await fetch_weather("Bengaluru", 12.97, 77.59)
    assert w1 is not None and w1["source"] == "live" and w1["is_rainy"] is True
    w2 = await fetch_weather("Bengaluru", 12.97, 77.59)
    assert w2 is not None and w2["source"] == "cached"

    # 2. Malformed response returns None cleanly
    _cache.clear()
    async def bad_get(self, url, **kwargs):
        return FakeResp({"unexpected": "shape"})
    monkeypatch.setattr(httpx.AsyncClient, "get", bad_get)
    assert await fetch_weather("Hyderabad", 17.38, 78.48) is None

    # 3. Timeout returns None cleanly
    async def timeout_get(self, url, **kwargs):
        raise httpx.TimeoutException("timeout")
    monkeypatch.setattr(httpx.AsyncClient, "get", timeout_get)
    assert await fetch_weather("Pune", 18.52, 73.85) is None

    monkeypatch.setenv("WEATHER_ENABLED", "0")
    config.reload_settings()
