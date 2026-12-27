"""Initial Phase 2 schema baseline (safe additive upgrade for existing DBs).

Revision ID: 0001_phase2_schema
Revises:
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0001_phase2_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    tables = set(insp.get_table_names())
    is_pg = bind.dialect.name == "postgresql"

    if "users" not in tables:
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("email", sa.String(200), unique=True, nullable=True),
            sa.Column("password_hash", sa.Text(), nullable=True),
            sa.Column("display_name", sa.String(120), nullable=True),
            sa.Column("city", sa.String(64), nullable=False),
            sa.Column("diet", sa.String(32), nullable=False),
            sa.Column("allergens_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("budget", sa.Integer(), nullable=False, server_default="500"),
            sa.Column("address", sa.String(255), nullable=False, server_default="City centre"),
            sa.Column("lat", sa.Float(), nullable=True),
            sa.Column("lng", sa.Float(), nullable=True),
            sa.Column("filters_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("alternative_text", sa.Text(), nullable=True),
            sa.Column("context_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE" if is_pg else "1")),
            sa.Column("created_at", sa.Float(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.Float(), nullable=False, server_default="0"),
            sa.CheckConstraint("budget > 0", name="ck_users_budget_positive"),
        )
    else:
        ucols = {c["name"] for c in insp.get_columns("users")}
        if "display_name" not in ucols:
            op.add_column("users", sa.Column("display_name", sa.String(120), nullable=True))
        if "is_active" not in ucols:
            op.add_column(
                "users",
                sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE" if is_pg else "1")),
            )
        if "updated_at" not in ucols:
            op.add_column("users", sa.Column("updated_at", sa.Float(), nullable=False, server_default="0"))

    if "sessions" not in tables:
        op.create_table(
            "sessions",
            sa.Column("digest", sa.String(64), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("expires_at", sa.Float(), nullable=False),
            sa.Column("revoked_at", sa.Float(), nullable=True),
            sa.Column("created_at", sa.Float(), nullable=False, server_default="0"),
        )
        op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
        op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])
    else:
        scols = {c["name"] for c in insp.get_columns("sessions")}
        if "revoked_at" not in scols:
            op.add_column("sessions", sa.Column("revoked_at", sa.Float(), nullable=True))
        sidx = {ix["name"] for ix in insp.get_indexes("sessions")}
        if "ix_sessions_expires_at" not in sidx:
            op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])

    if "restaurants" not in tables:
        op.create_table(
            "restaurants",
            sa.Column("id", sa.String(16), primary_key=True),
            sa.Column("name", sa.String(160), nullable=False),
            sa.Column("city", sa.String(64), nullable=False),
            sa.Column("cuisine", sa.String(64), nullable=False),
            sa.Column("raw_description", sa.Text(), nullable=False, server_default=""),
            sa.Column("lat", sa.Float(), nullable=False),
            sa.Column("lng", sa.Float(), nullable=False),
            sa.Column("rating", sa.Float(), nullable=False),
            sa.Column("open_hours", sa.String(32), nullable=False, server_default="10:00-23:00"),
            sa.Column("is_open", sa.Boolean(), nullable=False, server_default=sa.text("TRUE" if is_pg else "1")),
            sa.Column("price_band", sa.Integer(), nullable=False, server_default="2"),
        )
        op.create_index("ix_restaurants_city", "restaurants", ["city"])
        op.create_index("ix_restaurants_cuisine", "restaurants", ["cuisine"])

    if "dishes" not in tables:
        op.create_table(
            "dishes",
            sa.Column("id", sa.String(16), primary_key=True),
            sa.Column("restaurant_id", sa.String(16), sa.ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(160), nullable=False),
            sa.Column("veg_type", sa.String(16), nullable=False),
            sa.Column("jain_friendly", sa.Boolean(), nullable=False, server_default=sa.text("FALSE" if is_pg else "0")),
            sa.Column("spice_level", sa.Integer(), nullable=False, server_default="2"),
            sa.Column("allergens_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("price", sa.Integer(), nullable=False),
            sa.Column("prep_minutes", sa.Integer(), nullable=False),
            sa.Column("rating", sa.Float(), nullable=False),
        )
        op.create_index("ix_dishes_restaurant_id", "dishes", ["restaurant_id"])
        op.create_index("ix_dishes_veg_type", "dishes", ["veg_type"])

    if "cart_items" not in tables:
        op.create_table(
            "cart_items",
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("dish_id", sa.String(16), sa.ForeignKey("dishes.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.Column("updated_at", sa.Float(), nullable=False, server_default="0"),
            sa.CheckConstraint("quantity > 0", name="ck_cart_qty_positive"),
        )
    else:
        ccols = {c["name"] for c in insp.get_columns("cart_items")}
        if "updated_at" not in ccols:
            op.add_column("cart_items", sa.Column("updated_at", sa.Float(), nullable=False, server_default="0"))

    if "pending_confirmations" not in tables:
        op.create_table(
            "pending_confirmations",
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("confirmation_key", sa.String(128), unique=True, nullable=False),
            sa.Column("expires_at", sa.Float(), nullable=False),
            sa.Column("requires_second", sa.Boolean(), nullable=False, server_default=sa.text("FALSE" if is_pg else "0")),
            sa.Column("stage", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("snapshot_json", sa.Text(), nullable=False),
        )

    if "orders" not in tables:
        op.create_table(
            "orders",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("restaurant_id", sa.String(16), nullable=False),
            sa.Column("restaurant_name", sa.String(160), nullable=False),
            sa.Column("total", sa.Integer(), nullable=False),
            sa.Column("eta_minutes", sa.Integer(), nullable=False),
            sa.Column("budget", sa.Integer(), nullable=False),
            sa.Column("over_budget", sa.Boolean(), nullable=False, server_default=sa.text("FALSE" if is_pg else "0")),
            sa.Column("address", sa.String(255), nullable=False),
            sa.Column("created_at", sa.Float(), nullable=False),
            sa.Column("cancelled", sa.Boolean(), nullable=False, server_default=sa.text("FALSE" if is_pg else "0")),
            sa.Column("payload_json", sa.Text(), nullable=False),
        )
        op.create_index("ix_orders_user_created", "orders", ["user_id", "created_at"])

    if "group_orders" not in tables:
        op.create_table(
            "group_orders",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("host_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("restaurant_id", sa.String(16), sa.ForeignKey("restaurants.id"), nullable=False),
            sa.Column("title", sa.String(120), nullable=False, server_default="Group Order"),
            sa.Column("status", sa.String(24), nullable=False, server_default="OPEN"),
            sa.Column("created_at", sa.Float(), nullable=False, server_default="0"),
            sa.Column("expires_at", sa.Float(), nullable=False),
        )
        op.create_index("ix_group_orders_host_user_id", "group_orders", ["host_user_id"])

    if "group_order_items" not in tables:
        op.create_table(
            "group_order_items",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("group_id", sa.String(64), sa.ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False),
            sa.Column("participant_name", sa.String(80), nullable=False),
            sa.Column("diet", sa.String(32), nullable=False, server_default="nonveg"),
            sa.Column("allergens_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("dish_id", sa.String(16), sa.ForeignKey("dishes.id"), nullable=False),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.Float(), nullable=False, server_default="0"),
        )
        op.create_index("ix_group_order_items_group_id", "group_order_items", ["group_id"])


def downgrade() -> None:
    # Intentionally non-destructive baseline downgrade (never drops populated user/order tables).
    pass
