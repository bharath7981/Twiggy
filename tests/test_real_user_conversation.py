"""Phase 13 end-to-end real-user 12-turn conversation regression suite."""

from __future__ import annotations

import time

from tests.conftest import chat_turn


def _view_cart(c):
    return c.post("/api/view_cart/invoke", json={}).raise_for_status().json()


def test_complete_12_turn_real_user_conversation(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})

    # TURN 1: Mismatched city rejected — must NOT leak ₹299 or spicy
    t1, e1 = chat_turn(c, "Suggest me a spicy vegetarian meal under ₹300 in Hyderabad.")
    assert t1["kind"] == "clarify"
    assert "bengaluru" in t1["text"].lower()
    assert "search_restaurants" not in [e["tool"] for e in e1]
    assert _view_cart(c)["limit"] is None

    # TURN 2: Fresh Bengaluru search uses <500 (NOT 299!), ETA <= 30, peanut-free, veg
    t2, e2 = chat_turn(
        c,
        "I want vegetarian food under ₹500 delivered within 30 minutes. I am allergic to peanuts.",
    )
    recs2 = t2.get("recommendations") or []
    assert recs2
    assert all(
        r["veg_type"] == "veg" and "peanut" not in r["allergens"] and r["price"] < 500 and r["eta_minutes"] <= 30
        for r in recs2
    )
    search2 = [e["args"] for e in e2 if e["tool"] == "search_restaurants"][-1]
    assert search2["max_price"] == 499
    assert search2.get("min_spice") in (None, 0)

    # TURN 3: Add cheapest matching item (price then ETA tie-breaker)
    t3, _ = chat_turn(c, "Add the cheapest matching item to my cart.")
    assert t3["kind"] == "preview"
    expected_cheapest = min(recs2, key=lambda r: (r["price"], r["eta_minutes"], -r["rating"], r["id"]))
    assert t3["cart"]["items"][0]["id"] == expected_cheapest["id"]
    assert len(t3["cart"]["items"]) == 1

    # TURN 4: Confirm first order
    t4, _ = chat_turn(c, "Yes", t3["confirmation_id"])
    assert t4["kind"] == "ordered"
    first_order = t4["order"]

    # TURN 5: Cart is empty after placement — show latest order context
    t5, e5 = chat_turn(c, "Show my cart and total amount before placing the order.")
    assert "empty" in t5["text"].lower()
    assert "placed" in t5["text"].lower()
    assert str(first_order["total"]) in t5["text"]
    assert "add_to_cart" not in [e["tool"] for e in e5]

    # TURN 6: Change budget to ₹250 and suggest something else (safety preserved)
    t6, _ = chat_turn(c, "Actually, change my budget to ₹250 and suggest something else.")
    recs6 = t6.get("recommendations") or []
    assert recs6
    assert all(r["price"] <= 250 and r["veg_type"] == "veg" and "peanut" not in r["allergens"] for r in recs6)

    # TURN 7: Direct dish name "pani puri" resolves cleanly to Pani Puri (never Pav Bhaji!)
    t7, _ = chat_turn(c, "pani puri")
    assert t7["kind"] == "preview"
    pp_item = t7["cart"]["items"][0]
    assert "pani puri" in pp_item["name"].lower()
    assert "pav bhaji" not in pp_item["name"].lower()

    # TURN 8: View cart without mutating
    t8, e8 = chat_turn(c, "Show my cart and total amount before placing the order.")
    assert "pani puri" in t8["text"].lower()
    assert str(pp_item["price"]) in t8["text"]
    assert "add_to_cart" not in [e["tool"] for e in e8]

    # TURN 9: "Place panipuri order" previews existing cart — NO search, NO add, NO Pav Bhaji!
    t9, e9 = chat_turn(c, "Place panipuri order")
    tools9 = [e["tool"] for e in e9]
    assert "search_restaurants" not in tools9
    assert "add_to_cart" not in tools9
    assert "place_order" not in tools9
    assert t9["kind"] == "preview"
    assert len(t9["cart"]["items"]) == 1
    assert t9["cart"]["items"][0]["id"] == pp_item["id"]
    assert t9["cart"]["total"] == pp_item["price"]
    assert "pav bhaji" not in t9["text"].lower()

    # TURN 10: Confirm Pani Puri order
    t10, _ = chat_turn(c, "Yes", t9["confirmation_id"])
    assert t10["kind"] == "ordered"
    pp_order = t10["order"]
    assert pp_order["order_id"] != first_order["order_id"]
    assert "pani puri" in pp_order["items"][0]["name"].lower()

    # TURN 11: Order status retrieval
    t11, _ = chat_turn(c, "Can you tell me my order status?")
    assert t11["kind"] == "status"
    assert t11["order"]["order_id"] == pp_order["order_id"]

    # TURN 12: Cancel panipuri order (verify real lifecycle response — handles multiple cancellable orders safely!)
    t12, e12 = chat_turn(c, "Can you cancel panipuri order?")
    if t12["kind"] == "clarify":
        # Turn 3 also bought Pani Puri, so agent rightly asks which order ID to cancel instead of guessing!
        assert "multiple" in t12["text"].lower()
        assert "cancel_order" not in [e["tool"] for e in e12]
        t12b, _ = chat_turn(c, f"Cancel order #{pp_order['order_id']}")
        assert t12b["kind"] == "status"
        assert t12b["order"]["order_id"] == pp_order["order_id"]
        assert t12b["order"]["status"] in ("CANCELLED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
    else:
        assert t12["kind"] == "status"
        assert t12["order"]["order_id"] == pp_order["order_id"]
        if t12["order"]["status"] == "CANCELLED":
            assert "cancelled" in t12["text"].lower()
        else:
            assert t12["order"]["status"] in ("PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
            assert "no longer available" in t12["text"].lower() or "delivered" in t12["text"].lower()


def test_duplicate_client_request_id_is_skipped(make_client):
    c = make_client({"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500})
    req_id = "dup-req-phase13-001"
    r1 = c.post("/api/chat", json={"text": "pani puri", "client_request_id": req_id})
    r1.raise_for_status()
    r2 = c.post("/api/chat", json={"text": "pani puri", "client_request_id": req_id})
    r2.raise_for_status()
    import json
    ev2 = [json.loads(line[6:]) for line in r2.text.splitlines() if line.startswith("data: ")]
    res2 = ev2[-1]["result"]
    assert res2.get("duplicate_request") is True
    assert len(_view_cart(c)["items"]) == 1
