"""Group order regression tests (Task 9)."""

from __future__ import annotations

import httpx
import pytest


def test_group_order_happy_path_and_validations(server_url: str, make_client, dataset):
    host = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    other = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})

    # 8. Closed restaurant rejected
    r_closed = host.post("/api/group", json={"restaurant_id": "R013", "title": "Closed"})
    assert r_closed.status_code == 400

    # 1. Host creates group order
    g = host.post("/api/group", json={"restaurant_id": "R001", "title": "Team Lunch"}).raise_for_status().json()
    gid = g["id"]

    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as friend:
        # 2. Participant opens valid invitation
        view = friend.get(f"/api/group/{gid}").raise_for_status().json()
        assert view["status"] == "OPEN" and view["restaurant"]["id"] == "R001"

        # 3. Compatible dish added
        added = friend.post(
            f"/api/group/{gid}/items",
            json={"participant_name": "Aarav", "dish_id": "D0001", "quantity": 1, "diet": "veg", "allergens": ["peanut"]},
        )
        assert added.status_code == 200
        assert len(added.json()["items"]) == 1

        # 4. Invalid dish (wrong restaurant) rejected
        wrong_dish = next(d["id"] for d in dataset["dishes"] if d["restaurant_id"] != "R001")
        assert friend.post(
            f"/api/group/{gid}/items",
            json={"participant_name": "Aarav", "dish_id": wrong_dish, "quantity": 1, "diet": "veg", "allergens": []},
        ).status_code == 400

        # 5. Incompatible allergen rejected
        all_dish = next(
            (d for d in dataset["dishes"] if d["restaurant_id"] == "R001" and d["allergens"]), None
        )
        if all_dish:
            assert friend.post(
                f"/api/group/{gid}/items",
                json={"participant_name": "Riya", "dish_id": all_dish["id"], "quantity": 1, "diet": "nonveg", "allergens": [all_dish["allergens"][0]]},
            ).status_code == 400

        # 6. Incompatible diet rejected
        nonveg_r1 = next(
            (d for d in dataset["dishes"] if d["restaurant_id"] == "R001" and d["veg_type"] != "veg"), None
        )
        if nonveg_r1:
            assert friend.post(
                f"/api/group/{gid}/items",
                json={"participant_name": "Diya", "dish_id": nonveg_r1["id"], "quantity": 1, "diet": "veg", "allergens": []},
            ).status_code == 400

        # 14. Invalid quantities rejected
        assert friend.post(
            f"/api/group/{gid}/items",
            json={"participant_name": "Aarav", "dish_id": "D0001", "quantity": 0, "diet": "veg", "allergens": []},
        ).status_code == 422
        assert friend.post(
            f"/api/group/{gid}/items",
            json={"participant_name": "Aarav", "dish_id": "D0001", "quantity": 21, "diet": "veg", "allergens": []},
        ).status_code == 422

        # 10. Non-host cannot checkout
        assert friend.post(f"/api/group/{gid}/checkout").status_code == 401
        assert other.post(f"/api/group/{gid}/checkout").status_code == 400

        # 9. Host loads group cart & status becomes LOADED
        loaded = host.post(f"/api/group/{gid}/checkout").raise_for_status().json()
        assert loaded["items"][0]["id"] == "D0001"

        # 11. Locked group rejects further changes
        assert friend.post(
            f"/api/group/{gid}/items",
            json={"participant_name": "Late", "dish_id": "D0001", "quantity": 1, "diet": "veg", "allergens": []},
        ).status_code == 400

    # 12. Group checkout still requires normal preview -> place_order confirmation
    assert host.post("/api/place_order/invoke", json={"confirmation_id": "fake"}).status_code == 400
    pv = host.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    placed = host.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status().json()
    assert placed["order"]["total"] == 343


def test_failed_group_checkout_preserves_host_cart(server_url: str, make_client, dataset):
    # Host is jain; find an open Bengaluru restaurant with a non-jain dish
    target = next(
        d
        for d in dataset["dishes"]
        if d["restaurant_id"] == "R001" and not d["jain_friendly"]
    )
    host = make_client({"diet": "jain", "allergens": [], "city": "Bengaluru", "budget": 5000})
    jain_dish = next(d for d in dataset["dishes"] if d["restaurant_id"] == "R001" and d["veg_type"] == "veg" and d["jain_friendly"])
    host.post("/api/add_to_cart/invoke", json={"dish_id": jain_dish["id"], "quantity": 1}).raise_for_status()

    g = host.post("/api/group", json={"restaurant_id": "R001", "title": "Mixed"}).raise_for_status().json()
    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as friend:
        friend.post(
            f"/api/group/{g['id']}/items",
            json={"participant_name": "Sam", "dish_id": target["id"], "quantity": 1, "diet": "nonveg", "allergens": []},
        ).raise_for_status()

    # Checkout fails under host's Jain guardrails and host cart stays intact
    assert host.post(f"/api/group/{g['id']}/checkout").status_code == 400
    cart = host.post("/api/view_cart/invoke", json={}).json()
    assert len(cart["items"]) == 1 and cart["items"][0]["id"] == jain_dish["id"]


def test_participant_cannot_remove_another_participants_item(server_url: str, make_client):
    host = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    g = host.post("/api/group", json={"restaurant_id": "R001", "title": "Perms"}).raise_for_status().json()
    with httpx.Client(base_url=server_url, trust_env=False, timeout=15) as alice, \
        httpx.Client(base_url=server_url, trust_env=False, timeout=15) as bob:
        added_a = alice.post(
            f"/api/group/{g['id']}/items",
            json={"participant_name": "Alice", "dish_id": "D0001", "quantity": 1, "diet": "veg", "allergens": []},
        ).raise_for_status().json()
        tok_a = added_a["participant_token"]
        item_id = added_a["items"][0]["id"]

        # Unauthenticated Bob rejected with 401
        resp_unauth = bob.delete(f"/api/group/{g['id']}/items/{item_id}")
        assert resp_unauth.status_code == 401

        # Bob with his own distinct participant token rejected with 403
        bob_join = bob.post(
            f"/api/group/{g['id']}/join",
            json={"display_name": "Bob", "diet": "veg", "allergens": []},
        ).raise_for_status().json()
        resp_forbid = bob.delete(
            f"/api/group/{g['id']}/items/{item_id}",
            headers={"X-Participant-Token": bob_join["participant_token"]},
        )
        assert resp_forbid.status_code == 403

        # Alice can remove her own item with her token
        resp_ok = alice.delete(
            f"/api/group/{g['id']}/items/{item_id}",
            headers={"X-Participant-Token": tok_a},
        )
        assert resp_ok.status_code == 200
        assert resp_ok.json()["items"] == []
