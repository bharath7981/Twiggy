"""Additive Phase 8 schema: group participants, events, ownership columns, and favourites.

Revision ID: 0003_phase8_bonus
Revises: 0002_phase6_conversations
Create Date: 2026-12-25
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0003_phase8_bonus"
down_revision = "0002_phase6_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    tables = set(insp.get_table_names())
    is_pg = bind.dialect.name == "postgresql"

    if "group_orders" in tables:
        gcols = {c["name"] for c in insp.get_columns("group_orders")}
        if "cart_version" not in gcols:
            op.add_column("group_orders", sa.Column("cart_version", sa.Integer(), nullable=False, server_default="1"))
        if "spending_limit" not in gcols:
            op.add_column("group_orders", sa.Column("spending_limit", sa.Integer(), nullable=True))
        if "invitation_digest" not in gcols:
            op.add_column("group_orders", sa.Column("invitation_digest", sa.String(64), nullable=True))
        if "invitation_revoked_at" not in gcols:
            op.add_column("group_orders", sa.Column("invitation_revoked_at", sa.Float(), nullable=True))
        if "order_id" not in gcols:
            op.add_column("group_orders", sa.Column("order_id", sa.String(64), nullable=True))
        if "updated_at" not in gcols:
            op.add_column("group_orders", sa.Column("updated_at", sa.Float(), nullable=False, server_default="0"))

    if "group_order_items" in tables:
        icols = {c["name"] for c in insp.get_columns("group_order_items")}
        if "participant_id" not in icols:
            op.add_column("group_order_items", sa.Column("participant_id", sa.String(64), nullable=True))
            op.create_index("ix_group_order_items_participant_id", "group_order_items", ["participant_id"])
        if "updated_at" not in icols:
            op.add_column("group_order_items", sa.Column("updated_at", sa.Float(), nullable=False, server_default="0"))

    if "group_participants" not in tables:
        op.create_table(
            "group_participants",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("group_id", sa.String(64), sa.ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("display_name", sa.String(80), nullable=False),
            sa.Column("role", sa.String(16), nullable=False, server_default="PARTICIPANT"),
            sa.Column("credential_digest", sa.String(64), unique=True, nullable=False),
            sa.Column("diet", sa.String(32), nullable=False, server_default="nonveg"),
            sa.Column("allergens_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE" if is_pg else "1")),
            sa.Column("ready_status", sa.Boolean(), nullable=False, server_default=sa.text("FALSE" if is_pg else "0")),
            sa.Column("joined_at", sa.Float(), nullable=False, server_default="0"),
            sa.Column("last_active_at", sa.Float(), nullable=False, server_default="0"),
        )
        op.create_index("ix_group_participants_group_id", "group_participants", ["group_id"])
        op.create_index("ix_group_participants_credential_digest", "group_participants", ["credential_digest"], unique=True)

    if "group_events" not in tables:
        op.create_table(
            "group_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("group_id", sa.String(64), sa.ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False),
            sa.Column("event_type", sa.String(40), nullable=False),
            sa.Column("message", sa.String(240), nullable=False),
            sa.Column("cart_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.Float(), nullable=False, server_default="0"),
        )
        op.create_index("ix_group_events_group_id", "group_events", ["group_id", "id"])

    if "user_favourites" not in tables:
        op.create_table(
            "user_favourites",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("target_id", sa.String(16), nullable=False),
            sa.Column("created_at", sa.Float(), nullable=False, server_default="0"),
        )
        op.create_index("ix_user_favourites_user_id", "user_favourites", ["user_id"])


def downgrade() -> None:
    pass
