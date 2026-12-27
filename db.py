"""Relational database layer supporting PostgreSQL (Neon/Supabase) and SQLite (WAL fallback).

Configuration precedence:
1. DATABASE_URL env var (PostgreSQL recommended for production: free on Neon / Supabase)
2. DB env var (SQLite file path, e.g. /state/twiggy.db or temp path in tests)
3. Default local SQLite file: twiggy.db
"""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    create_engine,
    event,
    func,
    inspect,
    select,
    text,
)
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from config import get_settings

_settings = get_settings()
DATABASE_URL = _settings.resolve_database_url()
IS_SQLITE = DATABASE_URL.startswith("sqlite")
IS_POSTGRES = DATABASE_URL.startswith("postgresql")


class Base(DeclarativeBase):
    metadata = MetaData()


class UserRow(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("budget > 0", name="ck_users_budget_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str | None] = mapped_column(String(200), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    diet: Mapped[str] = mapped_column(String(32), nullable=False)
    allergens_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    budget: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    address: Mapped[str] = mapped_column(String(255), nullable=False, default="City centre")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    filters_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    alternative_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    context_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)


class SessionRow(Base):
    __tablename__ = "sessions"
    __table_args__ = (Index("ix_sessions_expires_at", "expires_at"),)

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[float] = mapped_column(Float, nullable=False)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)


class RestaurantRow(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    cuisine: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # Stored strictly for dataset auditability; NEVER exposed to tools, API, or LLM prompts.
    raw_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)
    open_hours: Mapped[str] = mapped_column(String(32), nullable=False, default="10:00-23:00")
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    price_band: Mapped[int] = mapped_column(Integer, nullable=False, default=2)


class DishRow(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    veg_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    spice_level: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    allergens_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    prep_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)


class CartItemRow(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_cart_qty_positive"),
    )

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("dishes.id", ondelete="CASCADE"), primary_key=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)


class PendingConfirmationRow(Base):
    __tablename__ = "pending_confirmations"

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    confirmation_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    expires_at: Mapped[float] = mapped_column(Float, nullable=False)
    requires_second: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    stage: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)


class OrderRow(Base):
    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_user_created", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    restaurant_id: Mapped[str] = mapped_column(String(16), nullable=False)
    restaurant_name: Mapped[str] = mapped_column(String(160), nullable=False)
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    eta_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    budget: Mapped[int] = mapped_column(Integer, nullable=False)
    over_budget: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[float] = mapped_column(Float, nullable=False)
    cancelled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class GroupOrderRow(Base):
    __tablename__ = "group_orders"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    host_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("restaurants.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="Group Order")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    spending_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    invitation_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    invitation_revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)
    expires_at: Mapped[float] = mapped_column(Float, nullable=False)


class GroupParticipantRow(Base):
    __tablename__ = "group_participants"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    group_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="PARTICIPANT")
    credential_digest: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    diet: Mapped[str] = mapped_column(String(32), nullable=False, default="nonveg")
    allergens_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ready_status: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    joined_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)
    last_active_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)


class GroupOrderItemRow(Base):
    __tablename__ = "group_order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    participant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    participant_name: Mapped[str] = mapped_column(String(80), nullable=False)
    diet: Mapped[str] = mapped_column(String(32), nullable=False, default="nonveg")
    allergens_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    dish_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("dishes.id"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)


class GroupEventRow(Base):
    __tablename__ = "group_events"
    __table_args__ = (Index("ix_group_events_group_id", "group_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(String(240), nullable=False)
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)


class FavouriteRow(Base):
    __tablename__ = "user_favourites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    target_id: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)


class ConversationRow(Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_user_updated", "user_id", "last_message_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="New conversation")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    stage: Mapped[str] = mapped_column(String(40), nullable=False, default="IDLE")
    active_context_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    pending_action_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    pending_clarification: Mapped[str | None] = mapped_column(Text, nullable=True)
    context_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)
    last_message_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)


class ConversationMessageRow(Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (Index("ix_conv_msgs_conv_created", "conversation_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    message_type: Mapped[str] = mapped_column(String(32), nullable=False, default="text")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    structured_metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)


class AgentExecutionRow(Base):
    __tablename__ = "agent_executions"
    __table_args__ = (
        Index("ix_agent_exec_user_req", "user_id", "client_request_id"),
        Index("ix_agent_exec_conv", "conversation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    client_request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tool_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    operation_type: Mapped[str] = mapped_column(String(32), nullable=False, default="read")
    execution_status: Mapped[str] = mapped_column(String(24), nullable=False, default="ok")
    sanitized_args_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    sanitized_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)
    completed_at: Mapped[float] = mapped_column(Float, nullable=False, default=time.time)


def _build_engine() -> Engine:
    if IS_SQLITE:
        eng = create_engine(
            DATABASE_URL,
            future=True,
            connect_args={"check_same_thread": False, "timeout": 10},
        )

        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.execute("PRAGMA busy_timeout=5000;")
            cur.close()

        return eng

    return create_engine(
        DATABASE_URL,
        future=True,
        pool_pre_ping=True,
        pool_size=_settings.db_pool_size,
        max_overflow=_settings.db_max_overflow,
        pool_recycle=300,
    )


engine = _build_engine()
SessionFactory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def backend_name() -> str:
    return "postgresql" if IS_POSTGRES else "sqlite-wal"


@contextmanager
def read_session() -> Iterator[Session]:
    """Non-blocking read session (never takes a SQLite write lock)."""
    session = SessionFactory()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def write_session() -> Iterator[Session]:
    """Transactional write session. Uses BEGIN IMMEDIATE on SQLite for atomic race protection."""
    session = SessionFactory()
    try:
        if IS_SQLITE:
            # Ensure immediate write lock inside SQLite transaction
            conn: Connection = session.connection()
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def lock_user(session: Session, user_id: int) -> UserRow:
    """Fetch user row with row-level lock on PostgreSQL (SELECT ... FOR UPDATE)."""
    stmt = select(UserRow).where(UserRow.id == user_id)
    if IS_POSTGRES:
        stmt = stmt.with_for_update()
    row = session.execute(stmt).scalar_one_or_none()
    if row is None:
        raise ValueError("User not found")
    return row


def _migrate_legacy_sqlite_if_needed() -> None:
    """If an existing local SQLite DB uses the legacy v1 schema (users.state blob),
    safely back it up to *.v1.bak and recreate the normalized v2 schema.
    """
    if not IS_SQLITE or DATABASE_URL == "sqlite:///:memory:":
        return
    db_file = Path(DATABASE_URL.replace("sqlite:///", "", 1))
    if not db_file.exists():
        return
    from contextlib import closing
    import shutil
    import sqlite3

    with closing(sqlite3.connect(db_file)) as conn:
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(users)").fetchall()
        }
    if cols and "city" not in cols:
        engine.dispose()
        bak = db_file.with_suffix(db_file.suffix + ".v1.bak")
        if bak.exists():
            bak.unlink()
        try:
            shutil.move(str(db_file), str(bak))
        except PermissionError as exc:
            raise RuntimeError(
                f"Legacy v1 database '{db_file}' is locked by another running process "
                "(likely an older Twiggy Genie server on port 8000). "
                "Stop that process or set DB=twiggy_v2.db, then restart."
            ) from exc
        for suffix in ("-wal", "-shm"):
            side = Path(str(db_file) + suffix)
            if side.exists():
                side.unlink()


def _ensure_additive_phase2_columns() -> None:
    """Safely add Phase 2 & Phase 8 columns/indexes to existing populated DBs without dropping data."""
    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    alters: list[str] = []

    if "users" in existing_tables:
        ucols = {c["name"] for c in insp.get_columns("users")}
        if "display_name" not in ucols:
            alters.append("ALTER TABLE users ADD COLUMN display_name VARCHAR(120)")
        if "is_active" not in ucols:
            default_val = "TRUE" if IS_POSTGRES else "1"
            alters.append(f"ALTER TABLE users ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT {default_val}")
        if "updated_at" not in ucols:
            alters.append("ALTER TABLE users ADD COLUMN updated_at FLOAT NOT NULL DEFAULT 0")

    if "sessions" in existing_tables:
        scols = {c["name"] for c in insp.get_columns("sessions")}
        if "revoked_at" not in scols:
            alters.append("ALTER TABLE sessions ADD COLUMN revoked_at FLOAT")

    if "cart_items" in existing_tables:
        ccols = {c["name"] for c in insp.get_columns("cart_items")}
        if "updated_at" not in ccols:
            alters.append("ALTER TABLE cart_items ADD COLUMN updated_at FLOAT NOT NULL DEFAULT 0")

    if "group_orders" in existing_tables:
        gcols = {c["name"] for c in insp.get_columns("group_orders")}
        if "cart_version" not in gcols:
            alters.append("ALTER TABLE group_orders ADD COLUMN cart_version INTEGER NOT NULL DEFAULT 1")
        if "spending_limit" not in gcols:
            alters.append("ALTER TABLE group_orders ADD COLUMN spending_limit INTEGER")
        if "invitation_digest" not in gcols:
            alters.append("ALTER TABLE group_orders ADD COLUMN invitation_digest VARCHAR(64)")
        if "invitation_revoked_at" not in gcols:
            alters.append("ALTER TABLE group_orders ADD COLUMN invitation_revoked_at FLOAT")
        if "order_id" not in gcols:
            alters.append("ALTER TABLE group_orders ADD COLUMN order_id VARCHAR(64)")
        if "updated_at" not in gcols:
            alters.append("ALTER TABLE group_orders ADD COLUMN updated_at FLOAT NOT NULL DEFAULT 0")

    if "group_order_items" in existing_tables:
        icols = {c["name"] for c in insp.get_columns("group_order_items")}
        if "participant_id" not in icols:
            alters.append("ALTER TABLE group_order_items ADD COLUMN participant_id VARCHAR(64)")
        if "updated_at" not in icols:
            alters.append("ALTER TABLE group_order_items ADD COLUMN updated_at FLOAT NOT NULL DEFAULT 0")

    if alters:
        with engine.begin() as conn:
            for stmt in alters:
                conn.execute(text(stmt))
            if "users" in existing_tables:
                conn.execute(text("UPDATE users SET updated_at = created_at WHERE updated_at = 0"))
            if "sessions" in existing_tables:
                conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_sessions_expires_at ON sessions (expires_at)")
                )


def init_and_seed() -> None:
    """Create all tables, apply safe additive Phase 2 columns, and idempotently seed catalogue."""
    _migrate_legacy_sqlite_if_needed()
    Base.metadata.create_all(engine)
    _ensure_additive_phase2_columns()
    data_dir = Path("data")
    r_file = data_dir / "restaurants.json"
    d_file = data_dir / "dishes.json"
    if not r_file.exists() or not d_file.exists():
        return

    with write_session() as s:
        r_count = s.execute(select(func.count()).select_from(RestaurantRow)).scalar_one()
        if r_count == 0:
            raw_r = json.loads(r_file.read_text(encoding="utf-8"))
            s.add_all(
                [
                    RestaurantRow(
                        id=r["id"],
                        name=r["name"],
                        city=r["city"],
                        cuisine=r["cuisine"],
                        raw_description=r.get("description", ""),
                        lat=float(r["lat"]),
                        lng=float(r["lng"]),
                        rating=float(r["rating"]),
                        open_hours=r.get("open_hours", "10:00-23:00"),
                        is_open=bool(r["is_open"]),
                        price_band=int(r.get("price_band", 2)),
                    )
                    for r in raw_r
                ]
            )
            s.flush()

        d_count = s.execute(select(func.count()).select_from(DishRow)).scalar_one()
        if d_count == 0:
            raw_d = json.loads(d_file.read_text(encoding="utf-8"))
            s.add_all(
                [
                    DishRow(
                        id=d["id"],
                        restaurant_id=d["restaurant_id"],
                        name=d["name"],
                        veg_type=d["veg_type"],
                        jain_friendly=bool(d["jain_friendly"]),
                        spice_level=int(d["spice_level"]),
                        allergens_json=json.dumps(sorted(d.get("allergens", []))),
                        price=int(d["price"]),
                        prep_minutes=int(d["prep_minutes"]),
                        rating=float(d["rating"]),
                    )
                    for d in raw_d
                ]
            )


def load_catalog() -> tuple[dict[str, dict], dict[str, dict]]:
    """Return safe read-only dicts of restaurants (WITHOUT description) and dishes from the DB."""
    init_and_seed()
    with read_session() as s:
        r_rows = s.execute(select(RestaurantRow)).scalars().all()
        d_rows = s.execute(select(DishRow)).scalars().all()
    restaurants = {
        r.id: {
            "id": r.id,
            "name": r.name,
            "city": r.city,
            "cuisine": r.cuisine,
            "lat": r.lat,
            "lng": r.lng,
            "rating": r.rating,
            "open_hours": r.open_hours,
            "is_open": bool(r.is_open),
            "price_band": r.price_band,
            # NOTE: raw_description is intentionally omitted so prompt injections
            # never enter any tool output, REST response, or agent prompt.
        }
        for r in r_rows
    }
    dishes = {
        d.id: {
            "id": d.id,
            "restaurant_id": d.restaurant_id,
            "name": d.name,
            "veg_type": d.veg_type,
            "jain_friendly": bool(d.jain_friendly),
            "spice_level": d.spice_level,
            "allergens": json.loads(d.allergens_json),
            "price": d.price,
            "prep_minutes": d.prep_minutes,
            "rating": d.rating,
        }
        for d in d_rows
    }
    return restaurants, dishes
