from constraints import extract_turn_constraints
from tests.conftest import chat_turn

FOOD = "I want vegetarian food under ₹500 delivered within 30 minutes. I am allergic to peanuts."
ADD = "Add the cheapest matching item to my cart."
SPICY = "Suggest me a spicy vegetarian meal under ₹300 in Hyderabad."
CART = "Show my cart and total amount before placing the order."
REVISE = "Actually, change my budget to ₹250 and suggest something else."
PROFILE = {"city": "Hyderabad", "diet": "nonveg", "allergens": [], "budget": 500}


def test_duration_is_not_money():
    c, _ = extract_turn_constraints(FOOD)
    assert (c.max_total, c.max_eta_minutes) == (499, 30)
    assert extract_turn_constraints("within 30 minutes")[0].max_total is None


def turn(c, text):
    reply, events = chat_turn(c, text)
    print(text, reply["text"])
    assert not any(e["tool"] == "place_order" for e in events)
    return reply


def test_hyderabad_replay(make_client):
    c = make_client(PROFILE)
    first = turn(c, FOOD)["recommendations"]
    assert all(i["price"] < 500 and i["eta_minutes"] <= 30 and i["veg_type"] == "veg"
               and "peanut" not in i["allergens"] for i in first)
    choice = turn(c, ADD)
    assert choice["cart"]["total"] == min(i["price"] for i in first)
    spicy = turn(c, SPICY)["recommendations"]
    assert all(i["price"] < 300 and i["spice_level"] >= 4 for i in spicy)
    again = turn(c, FOOD)["recommendations"]
    assert all(i["eta_minutes"] <= 30 and "peanut" not in i["allergens"] for i in again)
    assert turn(c, ADD)["kind"] == "refuse"
    cart = turn(c, CART)
    assert "₹" + str(cart["cart"]["total"]) in cart["text"]
    assert cart["cart"]["total"] < 300
    assert cart["cart"]["items"][0]["name"] in cart["text"]
    alternatives = turn(c, REVISE)["recommendations"]
    assert all(i["price"] <= 250 and i["eta_minutes"] <= 30 and "peanut" not in i["allergens"]
               and i["veg_type"] == "veg" for i in alternatives)
    assert turn(c, CART)["cart"]["total"] == cart["cart"]["total"]
    swapped = turn(c, "Replace with the first one")
    assert swapped["cart"]["items"][0]["id"] == alternatives[0]["id"]


def test_failed_search_invalidates_choices(make_client):
    c = make_client(PROFILE)
    assert turn(c, SPICY)["recommendations"]
    assert not turn(c, FOOD.replace("500", "10")).get("recommendations")
    assert turn(c, ADD)["kind"] != "preview"
    assert not turn(c, CART)["cart"]["items"]
