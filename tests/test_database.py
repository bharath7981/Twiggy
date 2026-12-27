"""Database foundation tests using isolated temp SQLite DBs (Task 5)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent


def _run_py(code: str, env_overrides: dict[str, str]) -> str:
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.update(env_overrides)
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def test_fresh_init_idempotent_seeding_and_persistence(tmp_path: Path):
    db_file = str(tmp_path / "isolated.db")
    setup_code = """
import db, commerce
from sqlalchemy import select, func
commerce.create(commerce.Profile(city="Bengaluru", diet="veg", allergens=[], budget=1000))
with db.read_session() as s:
    u = s.execute(select(func.max(db.UserRow.id))).scalar_one()
    rc = s.execute(select(func.count()).select_from(db.RestaurantRow)).scalar_one()
    dc = s.execute(select(func.count()).select_from(db.DishRow)).scalar_one()
commerce.uid.set(u)
commerce.add_to_cart("D0001")
pv = commerce.preview_order()
o = commerce.place_order(pv.confirmation_id).order
print(f"{u}|{rc}|{dc}|{o.order_id}")
db.engine.dispose()
"""
    out1 = _run_py(setup_code, {"DB": db_file})
    uid_str, rc, dc, order_id = out1.splitlines()[-1].split("|")
    assert rc == "120" and dc == "3000"

    verify_code = f"""
import db, commerce
from sqlalchemy import select, func
db.init_and_seed()
with db.read_session() as s:
    rc = s.execute(select(func.count()).select_from(db.RestaurantRow)).scalar_one()
    dc = s.execute(select(func.count()).select_from(db.DishRow)).scalar_one()
    uc = s.execute(select(func.count()).select_from(db.UserRow)).scalar_one()
    fk = s.execute(db.text("PRAGMA foreign_keys")).scalar_one() if hasattr(db, "text") else None
commerce.uid.set({int(uid_str)})
o = commerce.track_order("{order_id}")
print(f"{{rc}}|{{dc}}|{{uc}}|{{o.total}}|{{o.order_id}}")
db.engine.dispose()
"""
    out2 = _run_py(verify_code, {"DB": db_file})
    rc2, dc2, uc2, total2, oid2 = out2.splitlines()[-1].split("|")
    assert rc2 == "120" and dc2 == "3000" and uc2 == "1"
    assert total2 == "343" and oid2 == order_id


def test_sqlite_foreign_keys_and_rollback(tmp_path: Path):
    db_file = str(tmp_path / "fk.db")
    code = """
from sqlalchemy import text
import db, commerce
with db.read_session() as s:
    fk = s.execute(text("PRAGMA foreign_keys")).scalar_one()
assert fk == 1, fk
# Verify failed transaction rolls back cart mutation
commerce.create(commerce.Profile(city="Bengaluru", diet="veg", allergens=["peanut"], budget=500))
from sqlalchemy import select, func
with db.read_session() as s:
    u = s.execute(select(func.max(db.UserRow.id))).scalar_one()
commerce.uid.set(u)
try:
    commerce.add_to_cart("D0001", max_total=100)
except ValueError:
    pass
assert len(commerce.view_cart().items) == 0
print("OK")
db.engine.dispose()
"""
    out = _run_py(code, {"DB": db_file})
    assert out.splitlines()[-1] == "OK"


def test_config_postgres_url_normalization():
    from config import Settings

    s1 = Settings(DATABASE_URL="postgres://u:p@host:5432/db?sslmode=require")
    assert s1.resolve_database_url() == "postgresql+psycopg://u:p@host:5432/db?sslmode=require"
    s2 = Settings(DATABASE_URL="postgresql://u:p@host:5432/db")
    assert s2.resolve_database_url() == "postgresql+psycopg://u:p@host:5432/db"
    summary = s2.safe_summary()
    assert "p@" not in str(summary) and "DATABASE_URL" not in str(summary)


def test_db_constraints_positive_budget_and_cart_qty(tmp_path: Path):
    db_file = str(tmp_path / "constraints.db")
    code = """
import pytest
from sqlalchemy.exc import IntegrityError
import db, commerce

# Negative budget rejected by CHECK constraint
try:
    with db.write_session() as s:
        s.add(db.UserRow(city="Bengaluru", diet="veg", budget=0))
        s.flush()
    raise AssertionError("Expected IntegrityError for budget=0")
except IntegrityError:
    pass

# Positive cart qty & duplicate cart row rejected
commerce.create(commerce.Profile(city="Bengaluru", diet="veg", allergens=[], budget=500))
from sqlalchemy import select, func
with db.read_session() as s:
    u = s.execute(select(func.max(db.UserRow.id))).scalar_one()

try:
    with db.write_session() as s:
        s.add(db.CartItemRow(user_id=u, dish_id="D0001", quantity=0))
        s.flush()
    raise AssertionError("Expected IntegrityError for quantity=0")
except IntegrityError:
    pass

with db.write_session() as s:
    s.add(db.CartItemRow(user_id=u, dish_id="D0001", quantity=1))
try:
    with db.write_session() as s:
        s.add(db.CartItemRow(user_id=u, dish_id="D0001", quantity=2))
        s.flush()
    raise AssertionError("Expected IntegrityError for duplicate cart row")
except IntegrityError:
    pass
print("CONSTRAINTS_OK")
db.engine.dispose()
"""
    out = _run_py(code, {"DB": db_file})
    assert out.splitlines()[-1] == "CONSTRAINTS_OK"


def test_alembic_upgrade_head_fresh_and_idempotent(tmp_path: Path):
    db_file = str(tmp_path / "alembic_fresh.db")
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env["DB"] = db_file
    # Run twice to confirm idempotency
    for _ in range(2):
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=str(ROOT),
            env=env,
            check=True,
            capture_output=True,
        )
    verify = """
from sqlalchemy import inspect
import db
insp = inspect(db.engine)
ucols = {c["name"] for c in insp.get_columns("users")}
scols = {c["name"] for c in insp.get_columns("sessions")}
ccols = {c["name"] for c in insp.get_columns("cart_items")}
assert {"display_name", "is_active", "updated_at"}.issubset(ucols)
assert "revoked_at" in scols
assert "updated_at" in ccols
db.init_and_seed()
print("ALEMBIC_OK")
db.engine.dispose()
"""
    out = _run_py(verify, {"DB": db_file})
    assert out.splitlines()[-1] == "ALEMBIC_OK"


def test_alembic_upgrade_on_existing_phase1_populated_db(tmp_path: Path):
    """Simulate a Phase 1 SQLite DB missing Phase 2 columns and upgrade without losing data."""
    import sqlite3
    from contextlib import closing

    db_file = tmp_path / "phase1_pop.db"
    with closing(sqlite3.connect(db_file)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE users(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email VARCHAR(200) UNIQUE,
                password_hash TEXT,
                city VARCHAR(64) NOT NULL,
                diet VARCHAR(32) NOT NULL,
                allergens_json TEXT NOT NULL DEFAULT '[]',
                budget INTEGER NOT NULL DEFAULT 500,
                address VARCHAR(255) NOT NULL DEFAULT 'City centre',
                lat FLOAT, lng FLOAT,
                filters_json TEXT NOT NULL DEFAULT '{}',
                alternative_text TEXT,
                context_json TEXT NOT NULL DEFAULT '{}',
                created_at FLOAT NOT NULL DEFAULT 100.0
            );
            CREATE TABLE sessions(
                digest VARCHAR(64) PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at FLOAT NOT NULL,
                created_at FLOAT NOT NULL DEFAULT 100.0
            );
            INSERT INTO users(email, city, diet, budget) VALUES('old@example.org', 'Hyderabad', 'veg', 700);
            INSERT INTO sessions(digest, user_id, expires_at) VALUES('abc123', 1, 9999999999.0);
            """
        )
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env["DB"] = str(db_file)
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(ROOT),
        env=env,
        check=True,
        capture_output=True,
    )
    verify = """
import db
from sqlalchemy import select
with db.read_session() as s:
    u = s.execute(select(db.UserRow).where(db.UserRow.email == "old@example.org")).scalar_one()
    assert u.budget == 700 and u.is_active is True
    sess = s.get(db.SessionRow, "abc123")
    assert sess is not None and sess.revoked_at is None
print("UPGRADE_PRESERVED_OK")
db.engine.dispose()
"""
    out = _run_py(verify, {"DB": str(db_file)})
    assert out.splitlines()[-1] == "UPGRADE_PRESERVED_OK"
