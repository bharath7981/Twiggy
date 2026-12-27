"""Transaction safety, concurrency, live closure & price-change tests (Tasks 12, 14, 19)."""

from __future__ import annotations

import concurrent.futures
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run_isolated(code: str, db_file: str) -> str:
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env["DB"] = db_file
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def test_restaurant_closes_after_preview_blocks_order(tmp_path: Path):
    db_file = str(tmp_path / "close_after_preview.db")
    code = """
import db, commerce
from sqlalchemy import select, func
commerce.create(commerce.Profile(city="Bengaluru", diet="veg", allergens=[], budget=5000))
with db.read_session() as s:
    u = s.execute(select(func.max(db.UserRow.id))).scalar_one()
commerce.uid.set(u)
commerce.add_to_cart("D0001", quantity=1)
pv = commerce.preview_order()
# Simulate restaurant R001 closing in DB after preview
with db.write_session() as s:
    r = s.get(db.RestaurantRow, "R001")
    r.is_open = False
try:
    commerce.place_order(pv.confirmation_id)
    raise AssertionError("Expected RESTAURANT_CLOSED")
except commerce.CommerceError as e:
    assert e.code == "RESTAURANT_CLOSED", e.code
# Cart remains viewable with conflict & can_checkout=False, no order placed
vc = commerce.view_cart()
assert vc.can_checkout is False and len(vc.conflicts) == 1
assert commerce.list_orders() == []
# Recovery via remove works cleanly
cleared = commerce.add_to_cart("D0001", quantity=0, mode="set")
assert cleared.items == []
print("CLOSE_GUARD_OK")
db.engine.dispose()
"""
    assert _run_isolated(code, db_file).splitlines()[-1] == "CLOSE_GUARD_OK"


def test_catalogue_price_change_after_preview_invalidates_order(tmp_path: Path):
    db_file = str(tmp_path / "price_change.db")
    code = """
import db, commerce
from sqlalchemy import select, func
commerce.create(commerce.Profile(city="Bengaluru", diet="veg", allergens=[], budget=5000))
with db.read_session() as s:
    u = s.execute(select(func.max(db.UserRow.id))).scalar_one()
commerce.uid.set(u)
commerce.add_to_cart("D0001", quantity=1)
pv = commerce.preview_order()
o_old = commerce.place_order(pv.confirmation_id).order
assert o_old.total == 343

# Add again, preview, then raise price in DB
commerce.add_to_cart("D0001", quantity=1)
pv2 = commerce.preview_order()
with db.write_session() as s:
    d = s.get(db.DishRow, "D0001")
    d.price = 400
try:
    commerce.place_order(pv2.confirmation_id)
    raise AssertionError("Expected PRICE_CHANGED")
except commerce.CommerceError as e:
    assert e.code == "PRICE_CHANGED", e.code

# Historical order keeps approved ₹343 price!
assert commerce.track_order(o_old.order_id).total == 343
print("PRICE_GUARD_OK")
db.engine.dispose()
"""
    assert _run_isolated(code, db_file).splitlines()[-1] == "PRICE_GUARD_OK"


def test_concurrent_cart_additions_and_order_confirmation(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 10000})

    def add_one(_):
        return c.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1, "mode": "add"}).status_code

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        statuses = list(pool.map(add_one, range(4)))
    assert statuses == [200, 200, 200, 200]
    assert c.get("/api/cart").json()["items"][0]["quantity"] == 4

    pv = c.post("/api/orders/preview").raise_for_status().json()
    key = pv["confirmation_id"]

    def place(_):
        return c.post("/api/orders", json={"confirmation_id": key}).status_code

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        p_statuses = list(pool.map(place, range(4)))
    assert p_statuses.count(200) == 1
    assert p_statuses.count(400) == 3
    assert len(c.get("/api/orders").json()["orders"]) == 1
