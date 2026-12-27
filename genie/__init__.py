"""Twiggy Genie intelligent multi-turn agent package (Phase 6)."""

from genie.conversation import (
    append_message,
    archive_conversation,
    build_state_snapshot,
    create_conversation,
    delete_conversation,
    find_execution_by_client_request,
    get_conversation,
    get_messages,
    get_or_create_active_conversation,
    list_conversations,
    record_execution,
    sanitize_metadata,
    save_conversation_state,
    update_conversation,
)
from genie.dishes import DishIndex, DishResolution, base_dish_name, compact_key, normalize_dish_text
from genie.intents import (
    INTENT_TOOL_PERMISSIONS,
    AgentIntent,
    IntentEntities,
    IntentResult,
    IntentType,
    classify_intent,
    is_tool_allowed,
    resolve_reference,
    route_intent,
)
from genie.prompts import build_system_prompt
from genie.providers import estimate_cost, resolve_llm_config
from genie.recommendations import rank_recommendations, select_cheapest_item

__all__ = [
    "AgentIntent",
    "DishIndex",
    "DishResolution",
    "INTENT_TOOL_PERMISSIONS",
    "IntentEntities",
    "IntentResult",
    "IntentType",
    "append_message",
    "archive_conversation",
    "base_dish_name",
    "build_state_snapshot",
    "build_system_prompt",
    "classify_intent",
    "compact_key",
    "create_conversation",
    "delete_conversation",
    "estimate_cost",
    "find_execution_by_client_request",
    "get_conversation",
    "get_messages",
    "get_or_create_active_conversation",
    "is_tool_allowed",
    "list_conversations",
    "normalize_dish_text",
    "rank_recommendations",
    "record_execution",
    "resolve_llm_config",
    "resolve_reference",
    "route_intent",
    "sanitize_metadata",
    "save_conversation_state",
    "select_cheapest_item",
    "update_conversation",
]
