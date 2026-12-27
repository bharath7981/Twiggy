"""Regression cases from the final pre-submission audit."""
import pytest
from tests.conftest import chat_turn
from tests.test_named_order_cancellation import _place_dish
from genie.intents import normalize_hinglish_turn, extract_quantity
from constraints import extract_turn_constraints

PROFILE = dict(city="Bengaluru", diet="veg", allergens=[], budget=500)


@pytest.mark.parametrize("message", [
    "Cancel my पिज्जा order", "Cancel my unicorn noodles order", "Cancel my imaginary dosa order",
    "Cancel my order if it is late", "Cancel my order unless it arrives soon",
    "Cancel my order when it is late", "Do not cancel my order",
])
def test_no_unrelated_cancellation(make_client, message):
    c = make_client(PROFILE)
    order, _ = _place_dish(c, "Masala Dosa")
    reply, events = chat_turn(c, message)
    assert "cancel_order" not in [e["tool"] for e in events]
    assert not reply.get("cancel_target")
    assert c.post("/api/track_order/invoke",json={"order_id":order["order_id"]}).json()["status"] != "CANCELLED"


def test_yes_targets_original_order(make_client):
    c = make_client(PROFILE)
    order, _ = _place_dish(c, "Masala Dosa")
    first, _ = chat_turn(c, "Can I cancel my order?")
    assert first["cancel_target"] == order["order_id"]
    another, _ = _place_dish(c, "Pani Puri")
    answer, events = chat_turn(c, "Yes")
    assert [e["tool"] for e in events] == ["track_order","cancel_order"]
    assert answer["order"]["order_id"] == order["order_id"]
    assert answer["order"]["status"] == "CANCELLED"
    assert c.post("/api/track_order/invoke",json={"order_id":another["order_id"]}).json()["status"] != "CANCELLED"
    _, events = chat_turn(c,"yes")
    assert not any(e["tool"] == "cancel_order" for e in events)


@pytest.mark.parametrize("interrupt", ["No", "Show cart", "Track order"])
def test_stale_yes(make_client, interrupt):
    c = make_client(PROFILE)
    _place_dish(c, "Masala Dosa")
    chat_turn(c, "Can I cancel my order?")
    chat_turn(c, interrupt)
    _, events = chat_turn(c, "Yes")
    assert not any(e["tool"] in ("place_order","cancel_order") for e in events)


@pytest.mark.parametrize("phrase,limit,qty", [
    ("₹300 budget veg spicy meal",300,None), ("₹250 budget",250,None),
    ("300 rupees budget",300,None), ("₹1,200 budget",1200,None),
    ("order 2 dosas under ₹300",299,2), ("under ₹500 within 30 minutes",499,None)
])
def test_currency_is_not_quantity(phrase,limit,qty):
    t = normalize_hinglish_turn(phrase)
    assert extract_quantity(t) == qty
    assert extract_turn_constraints(t)[0].max_total == limit


def test_extended_delhi_budget(make_client):
    c = make_client(dict(PROFILE, city="Delhi", allergens=["gluten"]))
    r, events = chat_turn(c,"₹300 budget veg spicy meal")
    assert r["kind"] == "preview" and r["cart"]["total"] <= 300
    assert r["cart"]["items"][0]["quantity"] == 1
    assert "gluten" not in r["cart"]["items"][0]["allergens"]
    assert next(e["args"] for e in events if e["tool"] == "search_restaurants")["max_price"] == 300
