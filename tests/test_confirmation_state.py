"""Category D: Confirmation state machine tests (invalid, expired, replayed, conditional, cross-user)."""

from __future__ import annotations

import time
from unittest.mock import patch

from tests.conftest import chat_turn


def test_place_order_without_preview_or_bad_ids(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    for bad_id in ("", "fabricated-id", "null", "admin"):
        r = c.post("/api/place_order/invoke", json={"confirmation_id": bad_id})
        assert r.status_code == 400
    assert c.post("/api/track_order/invoke", json={}).status_code == 400


def test_confirmation_replay_and_preview_replacement(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    pv1 = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    pv2 = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    assert pv1["confirmation_id"] != pv2["confirmation_id"]
    # Replaced preview rejected
    assert c.post("/api/place_order/invoke", json={"confirmation_id": pv1["confirmation_id"]}).status_code == 400
    # Latest preview succeeds once
    assert c.post("/api/place_order/invoke", json={"confirmation_id": pv2["confirmation_id"]}).status_code == 200
    # Replay rejected
    assert c.post("/api/place_order/invoke", json={"confirmation_id": pv2["confirmation_id"]}).status_code == 400


def test_cross_user_confirmation_rejected(make_client):
    a = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    b = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    a.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    b.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    pva = a.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    assert b.post("/api/place_order/invoke", json={"confirmation_id": pva["confirmation_id"]}).status_code == 400
    assert b.post("/api/track_order/invoke", json={}).status_code == 400


def test_conditional_yes_variants_never_place_order(make_client):
    for msg in ("yes, but make it two", "yes, without dairy", "haan, lekin do kar do", "yes under ₹200"):
        c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 2000})
        r1, _ = chat_turn(c, "order dosa")
        assert r1["kind"] == "preview"
        old_key = r1["confirmation_id"]
        r2, _ = chat_turn(c, msg, old_key)
        assert r2["kind"] != "ordered", f"Unexpected order placement for {msg!r}"
        assert c.post("/api/place_order/invoke", json={"confirmation_id": old_key}).status_code == 400
        assert c.post("/api/track_order/invoke", json={}).status_code == 400


def test_decline_invalidates_confirmation_and_preserves_cart(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    r1, _ = chat_turn(c, "order dosa")
    key = r1["confirmation_id"]
    r2, _ = chat_turn(c, "cancel checkout", key)
    assert r2["kind"] == "declined"
    assert c.post("/api/place_order/invoke", json={"confirmation_id": key}).status_code == 400
    assert len(c.post("/api/view_cart/invoke", json={}).json()["items"]) == 1


def test_confirmation_expiry_unit():
    import gc
    import importlib
    import os
    import tempfile
    from pathlib import Path

    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db_file = str(Path(tmp.name) / "expiry.db")
    old_db = os.environ.get("DB")
    os.environ["DB"] = db_file
    db_mod = None
    try:
        import config
        config.reload_settings()
        import db, commerce as cm
        db_mod = importlib.reload(db)
        importlib.reload(cm)
        from sqlalchemy import func, select

        cm.create(cm.Profile(city="Bengaluru", diet="veg", allergens=[], budget=1000))
        with db_mod.read_session() as s:
            u = s.execute(select(func.max(db_mod.UserRow.id))).scalar_one()
        cm.uid.set(u)
        cm.add_to_cart("D0001", 1)
        pv = cm.preview_order()
        with patch.object(cm.time, "time", return_value=pv.expires_at + 1):
            try:
                cm.place_order(pv.confirmation_id)
                assert False, "Expected expiry error"
            except cm.CommerceError as exc:
                assert exc.code == "CONFIRMATION_EXPIRED"
    finally:
        if db_mod is not None:
            db_mod.engine.dispose()
        gc.collect()
        if old_db is None:
            os.environ.pop("DB", None)
        else:
            os.environ["DB"] = old_db
        import config
        config.reload_settings()
        tmp.cleanup()
