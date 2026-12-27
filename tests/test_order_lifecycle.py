"""Order lifecycle simulator & cancellation tests using controlled clock (Categories G & H)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_all_five_stages_cancellation_policy_and_errors(tmp_path: Path):
    db_file = str(tmp_path / "lifecycle.db")
    code = """
from unittest.mock import patch
from sqlalchemy import select, func
import db, commerce

commerce.create(commerce.Profile(city="Bengaluru", diet="veg", allergens=[], budget=5000))
with db.read_session() as s:
    u = s.execute(select(func.max(db.UserRow.id))).scalar_one()
commerce.uid.set(u)

commerce.add_to_cart("D0001", quantity=1)
pv = commerce.preview_order()
o = commerce.place_order(pv.confirmation_id).order
t0 = o.created_at
step = commerce.STEP

# Verify exact 5-stage forward progression
for i, expected in enumerate(["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]):
    with patch("commerce.time.time", return_value=t0 + i * step + 0.1):
        assert commerce.track_order(o.order_id).status == expected

# Delivered remains delivered far in the future
with patch("commerce.time.time", return_value=t0 + 100 * step):
    assert commerce.track_order(o.order_id).status == "DELIVERED"

# Cancellation rejected in PREPARING, OUT_FOR_DELIVERY, DELIVERED
for i in (2, 3, 4):
    with patch("commerce.time.time", return_value=t0 + i * step + 0.1):
        try:
            commerce.cancel_order(o.order_id)
            raise AssertionError(f"Should reject cancel at stage {i}")
        except commerce.CommerceError as e:
            assert e.code == "ORDER_CANNOT_BE_CANCELLED", e.code

# Cancel permitted in PLACED and ACCEPTED
for stage_idx in (0, 1):
    commerce.add_to_cart("D0001", quantity=1)
    pv2 = commerce.preview_order()
    o2 = commerce.place_order(pv2.confirmation_id).order
    with patch("commerce.time.time", return_value=o2.created_at + stage_idx * step + 0.1):
        cx = commerce.cancel_order(o2.order_id)
        assert cx.status == "CANCELLED"
        # Repeated cancellation returns ORDER_ALREADY_CANCELLED
        try:
            commerce.cancel_order(o2.order_id)
            raise AssertionError("Expected ORDER_ALREADY_CANCELLED")
        except commerce.CommerceError as e:
            assert e.code == "ORDER_ALREADY_CANCELLED", e.code
    # Cancelled remains cancelled even after delivery time passes
    with patch("commerce.time.time", return_value=o2.created_at + 50 * step):
        assert commerce.track_order(o2.order_id).status == "CANCELLED"

# Unknown order returns ORDER_NOT_FOUND
try:
    commerce.cancel_order("nonexistent")
    raise AssertionError("Expected ORDER_NOT_FOUND")
except commerce.CommerceError as e:
    assert e.code == "ORDER_NOT_FOUND"

# Order history preserves cancelled orders ordered newest first
hist = commerce.list_orders()
assert len(hist) == 3
assert sum(1 for h in hist if h["status"] == "CANCELLED") == 2
print("LIFECYCLE_OK")
db.engine.dispose()
"""
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env["DB"] = db_file
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True, text=True, check=True)
    assert proc.stdout.strip().splitlines()[-1] == "LIFECYCLE_OK"
