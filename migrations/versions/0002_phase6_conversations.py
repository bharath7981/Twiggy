"""Additive Phase 6 schema: conversations, conversation_messages, agent_executions.

Revision ID: 0002_phase6_conversations
Revises: 0001_phase2_schema
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0002_phase6_conversations"
down_revision = "0001_phase2_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    tables = set(insp.get_table_names())

    if "conversations" not in tables:
        op.create_table(
            "conversations",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("title", sa.String(120), nullable=False, server_default="New conversation"),
            sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
            sa.Column("stage", sa.String(40), nullable=False, server_default="IDLE"),
            sa.Column("active_context_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("pending_action_json", sa.Text(), nullable=True),
            sa.Column("pending_clarification", sa.Text(), nullable=True),
            sa.Column("context_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.Float(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.Float(), nullable=False, server_default="0"),
            sa.Column("last_message_at", sa.Float(), nullable=False, server_default="0"),
        )
        op.create_index("ix_conversations_user_id", "conversations", ["user_id"])
        op.create_index("ix_conversations_user_updated", "conversations", ["user_id", "last_message_at"])

    if "conversation_messages" not in tables:
        op.create_table(
            "conversation_messages",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("conversation_id", sa.String(64), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("role", sa.String(16), nullable=False),
            sa.Column("message_type", sa.String(32), nullable=False, server_default="text"),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("structured_metadata_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.Float(), nullable=False, server_default="0"),
        )
        op.create_index("ix_conversation_messages_conversation_id", "conversation_messages", ["conversation_id"])
        op.create_index("ix_conv_msgs_conv_created", "conversation_messages", ["conversation_id", "created_at"])

    if "agent_executions" not in tables:
        op.create_table(
            "agent_executions",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("conversation_id", sa.String(64), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("client_request_id", sa.String(128), nullable=True),
            sa.Column("tool_name", sa.String(64), nullable=True),
            sa.Column("operation_type", sa.String(32), nullable=False, server_default="read"),
            sa.Column("execution_status", sa.String(24), nullable=False, server_default="ok"),
            sa.Column("sanitized_args_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("sanitized_summary", sa.Text(), nullable=False, server_default=""),
            sa.Column("duration_ms", sa.Float(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.Float(), nullable=False, server_default="0"),
            sa.Column("completed_at", sa.Float(), nullable=False, server_default="0"),
        )
        op.create_index("ix_agent_exec_user_req", "agent_executions", ["user_id", "client_request_id"])
        op.create_index("ix_agent_exec_conv", "agent_executions", ["conversation_id", "created_at"])


def downgrade() -> None:
    # Non-destructive downgrade policy.
    pass
