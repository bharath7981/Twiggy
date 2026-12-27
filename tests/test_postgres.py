"""PostgreSQL integration tests (executed when DATABASE_URL points to PostgreSQL, e.g. CI or Neon)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PG_URL = os.getenv("DATABASE_URL", "").strip()
IS_PG = PG_URL.startswith(("postgres://", "postgresql://", "postgresql+psycopg://"))

pytestmark = pytest.mark.skipif(
    not IS_PG,
    reason="PostgreSQL DATABASE_URL not configured in this environment",
)


def test_postgres_migration_seeding_and_isolation():
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(ROOT),
        check=True,
    )
    code = """
import db, commerce
assert db.IS_POSTGRES
db.init_and_seed()
assert len(commerce.R) == 120 and len(commerce.D) == 3000
t1 = commerce.create(commerce.Profile(city="Hyderabad", diet="veg", allergens=["peanut"], budget=500))["token"]
t2 = commerce.create(commerce.Profile(city="Bengaluru", diet="nonveg", allergens=[], budget=1000))["token"]
u1 = commerce.verify_session_token(t1)
u2 = commerce.verify_session_token(t2)
assert u1 and u2 and u1 != u2
commerce.uid.set(u2)
commerce.add_to_cart("D0001")
pv = commerce.preview_order()
o = commerce.place_order(pv.confirmation_id).order
assert o.total == 343
commerce.uid.set(u1)
assert commerce.view_cart().items == []
print("POSTGRES_OK")
"""
    subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), check=True)
