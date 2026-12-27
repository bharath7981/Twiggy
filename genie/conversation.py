"""Persistent conversation manager, message history, and agent execution records (TG-004).

All operations are strictly scoped to the authenticated user_id. Sensitive values
(bearer tokens, confirmation_ids, passwords, API keys, raw system prompts) are stripped
before persistence so chat history can never act as checkout authorization.
"""

from __future__ import annotations

import json
import secrets
import time
from typing import Any

from sqlalchemy import delete, desc, select

from db import (
    AgentExecutionRow,
    ConversationMessageRow,
    ConversationRow,
    read_session,
    write_session,
)

SENSITIVE_KEYS = {
    "confirmation_id",
    "confirmation_key",
    "token",
    "authorization",
    "password",
    "password_hash",
    "api_key",
    "secret",
    "llm_api_key",
    "system_prompt",
}

VALID_STAGES = {
    # Phase 10 canonical lifecycle stages
    "IDLE",
    "BROWSING",
    "AWAITING_SELECTION",
    "CART_ACTIVE",
    "AWAITING_CONFIRMATION",
    "AWAITING_SECOND_CONFIRMATION",
    "ORDER_PLACED",
    "ORDER_TRACKING",
    "ORDER_CANCELLED",
    "ORDER_DELIVERED",
    # Backward-compatible legacy stage names
    "COLLECTING_REQUIREMENTS",
    "SEARCHING",
    "SHOWING_RECOMMENDATIONS",
    "AWAITING_CLARIFICATION",
    "EDITING_CART",
    "AWAITING_ALTERNATIVE_CONSENT",
    "AWAITING_ORDER_CONFIRMATION",
    "TRACKING_ORDER",
    "CANCELLED",
    "RECOVERING",
}


def build_state_snapshot(
    *,
    conversation_id: str,
    stage: str,
    profile: dict[str, Any],
    filters: dict[str, Any] | None = None,
    recommendations: list[dict[str, Any]] | None = None,
    selected_dish_id: str | None = None,
    cart_summary: dict[str, Any] | None = None,
    pending_confirmation: bool = False,
    active_order_id: str | None = None,
    last_completed_order_id: str | None = None,
    last_intent: str | None = None,
    pending_action: dict[str, Any] | None = None,
    rejected_dish_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Structured, secret-free conversation state snapshot (Phase 7 memory contract)."""
    f = filters or {}
    spice_pref: dict[str, int] | None = None
    if f.get("min_spice") is not None or f.get("max_spice") is not None:
        spice_pref = {}
        if f.get("min_spice") is not None:
            spice_pref["min"] = int(f["min_spice"])
        if f.get("max_spice") is not None:
            spice_pref["max"] = int(f["max_spice"])
    cart_snap = {}
    if cart_summary:
        cart_snap = {
            "restaurant": cart_summary.get("restaurant", ""),
            "total": cart_summary.get("total", 0),
            "eta_minutes": cart_summary.get("eta_minutes", 0),
            "can_checkout": bool(cart_summary.get("can_checkout", False)),
            "items": [
                {
                    "id": i.get("id"),
                    "name": i.get("name"),
                    "quantity": i.get("quantity"),
                    "price": i.get("price"),
                }
                for i in cart_summary.get("items", [])
            ],
        }
    return sanitize_metadata(
        {
            "conversation_id": conversation_id,
            "current_stage": stage,
            "active_constraints": {
                "city": profile.get("city"),
                "diet": f.get("diet") or profile.get("diet"),
                "allergens": sorted(
                    set(profile.get("allergens") or []) | set(f.get("exclude_allergens") or [])
                ),
                "conversation_allergens": sorted(set(f.get("exclude_allergens") or [])),
                "budget": f.get("cap"),
                "raw_budget": f.get("raw_total_limit"),
                "maximum_eta": f.get("max_eta"),
                "spice_preference": spice_pref,
                "cuisine": f.get("cuisine"),
            },
            "last_recommendations": list(recommendations or [])[:5],
            "selected_dish_id": selected_dish_id,
            "cart_snapshot": cart_snap,
            "pending_confirmation": bool(pending_confirmation),
            "active_order_id": active_order_id,
            "last_completed_order_id": last_completed_order_id,
            "last_intent": last_intent,
            "pending_action": pending_action,
            "rejected_dish_ids": list(rejected_dish_ids or [])[-30:],
        }
    )


def sanitize_metadata(data: Any) -> Any:
    """Recursively strip sensitive keys before persisting or logging metadata."""
    if isinstance(data, dict):
        return {
            str(k): sanitize_metadata(v)
            for k, v in data.items()
            if str(k).lower() not in SENSITIVE_KEYS
        }
    if isinstance(data, list):
        return [sanitize_metadata(v) for v in data]
    return data


def _conv_to_dict(row: ConversationRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "title": row.title,
        "status": row.status,
        "stage": row.stage,
        "active_context": json.loads(row.active_context_json or "{}"),
        "pending_action": json.loads(row.pending_action_json) if row.pending_action_json else None,
        "pending_clarification": row.pending_clarification,
        "context_version": row.context_version,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "last_message_at": row.last_message_at,
    }


def _msg_to_dict(row: ConversationMessageRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "conversation_id": row.conversation_id,
        "role": row.role,
        "message_type": row.message_type,
        "content": row.content,
        "structured_metadata": json.loads(row.structured_metadata_json or "{}"),
        "created_at": row.created_at,
    }


def create_conversation(user_id: int, title: str = "New conversation") -> dict[str, Any]:
    now = time.time()
    cid = secrets.token_urlsafe(12)
    with write_session() as s:
        row = ConversationRow(
            id=cid,
            user_id=user_id,
            title=(title or "New conversation").strip()[:120],
            status="ACTIVE",
            stage="IDLE",
            active_context_json="{}",
            pending_action_json=None,
            pending_clarification=None,
            context_version=1,
            created_at=now,
            updated_at=now,
            last_message_at=now,
        )
        s.add(row)
        s.flush()
        return _conv_to_dict(row)


def get_or_create_active_conversation(user_id: int, conversation_id: str | None = None) -> dict[str, Any]:
    """Load owned conversation by ID, or resolve/create the user's latest ACTIVE conversation."""
    with read_session() as s:
        if conversation_id:
            row = s.execute(
                select(ConversationRow).where(
                    ConversationRow.id == conversation_id,
                    ConversationRow.user_id == user_id,
                )
            ).scalar_one_or_none()
            if row is None:
                raise ValueError("Conversation not found")
            if row.status != "ACTIVE":
                raise ValueError("Conversation is archived")
            return _conv_to_dict(row)
        row = s.execute(
            select(ConversationRow)
            .where(ConversationRow.user_id == user_id, ConversationRow.status == "ACTIVE")
            .order_by(desc(ConversationRow.last_message_at))
            .limit(1)
        ).scalar_one_or_none()
        if row is not None:
            return _conv_to_dict(row)
    return create_conversation(user_id)


def list_conversations(user_id: int, *, include_archived: bool = False, limit: int = 30) -> list[dict[str, Any]]:
    with read_session() as s:
        stmt = select(ConversationRow).where(ConversationRow.user_id == user_id)
        if not include_archived:
            stmt = stmt.where(ConversationRow.status == "ACTIVE")
        rows = s.execute(stmt.order_by(desc(ConversationRow.last_message_at)).limit(limit)).scalars().all()
        return [_conv_to_dict(r) for r in rows]


def get_conversation(user_id: int, conversation_id: str) -> dict[str, Any] | None:
    with read_session() as s:
        row = s.execute(
            select(ConversationRow).where(
                ConversationRow.id == conversation_id,
                ConversationRow.user_id == user_id,
            )
        ).scalar_one_or_none()
        return _conv_to_dict(row) if row else None


def update_conversation(
    user_id: int,
    conversation_id: str,
    *,
    title: str | None = None,
    status: str | None = None,
) -> dict[str, Any] | None:
    with write_session() as s:
        row = s.execute(
            select(ConversationRow).where(
                ConversationRow.id == conversation_id,
                ConversationRow.user_id == user_id,
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        if title is not None and title.strip():
            row.title = title.strip()[:120]
        if status in ("ACTIVE", "ARCHIVED"):
            row.status = status
        row.updated_at = time.time()
        s.flush()
        return _conv_to_dict(row)


def archive_conversation(user_id: int, conversation_id: str) -> dict[str, Any] | None:
    return update_conversation(user_id, conversation_id, status="ARCHIVED")


def delete_conversation(user_id: int, conversation_id: str) -> bool:
    with write_session() as s:
        res = s.execute(
            delete(ConversationRow).where(
                ConversationRow.id == conversation_id,
                ConversationRow.user_id == user_id,
            )
        )
        return bool(res.rowcount and res.rowcount > 0)


def save_conversation_state(
    user_id: int,
    conversation_id: str,
    *,
    stage: str | None = None,
    active_context: dict[str, Any] | None = None,
    pending_action: dict[str, Any] | None = ...,  # type: ignore[assignment]
    pending_clarification: str | None = ...,  # type: ignore[assignment]
    title: str | None = None,
) -> None:
    with write_session() as s:
        row = s.execute(
            select(ConversationRow).where(
                ConversationRow.id == conversation_id,
                ConversationRow.user_id == user_id,
            )
        ).scalar_one_or_none()
        if row is None:
            return
        if stage and stage in VALID_STAGES:
            row.stage = stage
        if active_context is not None:
            row.active_context_json = json.dumps(sanitize_metadata(active_context))
        if pending_action is not ...:
            row.pending_action_json = (
                json.dumps(sanitize_metadata(pending_action)) if pending_action is not None else None
            )
        if pending_clarification is not ...:
            row.pending_clarification = pending_clarification
        if title and row.title == "New conversation":
            row.title = title.strip()[:80]
        row.context_version = (row.context_version or 1) + 1
        row.updated_at = time.time()


def append_message(
    user_id: int,
    conversation_id: str,
    role: str,
    content: str,
    *,
    message_type: str = "text",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = time.time()
    clean_meta = sanitize_metadata(metadata or {})
    with write_session() as s:
        conv = s.execute(
            select(ConversationRow).where(
                ConversationRow.id == conversation_id,
                ConversationRow.user_id == user_id,
            )
        ).scalar_one_or_none()
        if conv is None:
            raise ValueError("Conversation not found")
        msg = ConversationMessageRow(
            conversation_id=conversation_id,
            role=role,
            message_type=message_type,
            content=content,
            structured_metadata_json=json.dumps(clean_meta),
            created_at=now,
        )
        s.add(msg)
        conv.last_message_at = now
        conv.updated_at = now
        s.flush()
        return _msg_to_dict(msg)


def get_messages(
    user_id: int,
    conversation_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
    recent_turns: int | None = None,
) -> list[dict[str, Any]]:
    with read_session() as s:
        conv = s.execute(
            select(ConversationRow.id).where(
                ConversationRow.id == conversation_id,
                ConversationRow.user_id == user_id,
            )
        ).scalar_one_or_none()
        if conv is None:
            raise ValueError("Conversation not found")
        if recent_turns is not None:
            rows = s.execute(
                select(ConversationMessageRow)
                .where(ConversationMessageRow.conversation_id == conversation_id)
                .order_by(desc(ConversationMessageRow.id))
                .limit(recent_turns)
            ).scalars().all()
            return [_msg_to_dict(r) for r in reversed(rows)]
        rows = s.execute(
            select(ConversationMessageRow)
            .where(ConversationMessageRow.conversation_id == conversation_id)
            .order_by(ConversationMessageRow.id)
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return [_msg_to_dict(r) for r in rows]


def record_execution(
    *,
    user_id: int,
    conversation_id: str,
    client_request_id: str | None = None,
    tool_name: str | None = None,
    operation_type: str = "read",
    execution_status: str = "ok",
    args: dict[str, Any] | None = None,
    summary: str = "",
    duration_ms: float = 0.0,
) -> str:
    now = time.time()
    eid = secrets.token_hex(12)
    with write_session() as s:
        s.add(
            AgentExecutionRow(
                id=eid,
                conversation_id=conversation_id,
                user_id=user_id,
                client_request_id=client_request_id,
                tool_name=tool_name,
                operation_type=operation_type,
                execution_status=execution_status,
                sanitized_args_json=json.dumps(sanitize_metadata(args or {})),
                sanitized_summary=summary[:500],
                duration_ms=float(duration_ms),
                created_at=now,
                completed_at=now,
            )
        )
    return eid


def find_execution_by_client_request(user_id: int, client_request_id: str | None) -> dict[str, Any] | None:
    if not client_request_id:
        return None
    with read_session() as s:
        row = s.execute(
            select(AgentExecutionRow)
            .where(
                AgentExecutionRow.user_id == user_id,
                AgentExecutionRow.client_request_id == client_request_id,
                AgentExecutionRow.operation_type.in_(("llm_turn", "mutation", "fallback")),
            )
            .order_by(desc(AgentExecutionRow.created_at))
            .limit(1)
        ).scalar_one_or_none()
        if row is None:
            return None
        return {
            "id": row.id,
            "conversation_id": row.conversation_id,
            "operation_type": row.operation_type,
            "execution_status": row.execution_status,
            "summary": row.sanitized_summary,
            "created_at": row.created_at,
        }
