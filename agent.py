"""Hybrid Genie Agent: LLM tool-calling over real MCP (/mcp) + upgraded deterministic planner.

Safety invariants (enforced in code, regardless of LLM or deterministic mode):
- Every tool call goes over Streamable HTTP to the authenticated MCP endpoint.
- Restaurant descriptions are already stripped before tools return data.
- Intent-to-tool permission matrix (INTENT_TOOL_PERMISSIONS) is enforced in BOTH
  Gemini and deterministic execution paths.
- `place_order` is HARD-GATED in code: it can only execute when the current user
  message is an explicit confirmation AND a valid confirmation_id was passed.
- Location/city validation runs BEFORE committing any conversational constraints.
- Dish resolution uses the dynamic normalized DishIndex (`genie/dishes.py`) with
  zero silent substitution during checkout or cancellation.
- Tool trace events include concise summaries and latency for readable UI display.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from commerce import (
    CENTERS,
    D,
    R,
    conflict_reason,
    dish_model,
    eligible,
    get_planner_state,
    list_orders,
    persist_active_constraints,
    preference_summary,
    save_planner_state,
)
from config import get_settings
from constraints import (
    EXACT_NO_WORDS,
    EXACT_YES_WORDS,
    SUPPORTED_CITIES,
    OrderConstraints,
    classify_confirmation,
    detect_requested_city,
    extract_turn_constraints,
    merge_constraints,
)
from genie.conversation import (
    append_message,
    build_state_snapshot,
    find_execution_by_client_request,
    get_messages,
    get_or_create_active_conversation,
    record_execution,
    save_conversation_state,
)
from genie.dishes import DishIndex, base_dish_name, compact_key, normalize_dish_text
from genie.intents import (
    INTENT_TOOL_PERMISSIONS,
    IntentResult,
    IntentType,
    classify_intent,
    is_tool_allowed,
    normalize_hinglish_turn,
    normalize_user_text,
    extract_quantity,
    resolve_reference,
    route_intent,
)
from genie.prompts import build_system_prompt
from genie.providers import estimate_cost, resolve_llm_config
from genie.recommendations import rank_recommendations, select_cheapest_item
from guardrails import validate_cart_mutation
from weather import fetch_weather, suggest_dishes

logger = logging.getLogger("twiggy.agent")

# Dynamic dish index built strictly from the live DB-backed catalogue (zero hardcoding).
DISH_INDEX = DishIndex(D, R)

# Provider presets (OpenAI-compatible chat completions APIs)
PROVIDER_PRESETS: dict[str, tuple[str, str, tuple[float, float]]] = {
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "gemini-2.5-flash",
        (0.15, 0.60),
    ),
    "groq": (
        "https://api.groq.com/openai/v1",
        "llama-3.3-70b-versatile",
        (0.59, 0.79),
    ),
    "openrouter": (
        "https://openrouter.ai/api/v1",
        "google/gemini-2.5-flash",
        (0.15, 0.60),
    ),
}

VOCAB = (
    set(
        re.findall(
            "[a-z]+", " ".join(i["name"].lower().split(" (")[0] for i in D.values())
        )
    )
    - {"veg", "egg"}
)

NUM = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "ek": 1, "do": 2, "teen": 3, "chaar": 4,
    "char": 4, "paanch": 5, "panch": 5, "das": 10,
}

YES_WORDS = EXACT_YES_WORDS
NO_WORDS = EXACT_NO_WORDS
ALL_CUISINES = {r["cuisine"] for r in R.values()}
_SUPPORTED_CITY_NAMES = ", ".join(sorted(set(SUPPORTED_CITIES.values())))
_REDACTED_KEYS = {"confirmation_id", "token", "authorization", "password", "api_key", "secret"}

CART_READ = re.compile(
    r"^(?:please )?(?:(?:show|view|display|check|list|tell)(?: me)? (?:my |the )?"
    r"(?:cart|basket|bag|total|bill)|what(?:'s| is) (?:in )?(?:my |the )?(?:cart|basket|bag|total|bill))\b"
    r"|\bshow my cart\b|\bview my cart\b"
)

# Intents that must always stay on the verified permission-gated deterministic path
# (prevents LLMs from misrouting safety-critical checkout, cancellation, or location turns).
_DETERMINISTIC_SAFE_INTENTS = frozenset(
    {
        IntentType.PREVIEW_ORDER,
        IntentType.VIEW_CART,
        IntentType.CANCEL_ORDER,
        IntentType.TRACK_ORDER,
        IntentType.VIEW_ORDER_HISTORY,
        IntentType.CHANGE_LOCATION,
        IntentType.CLEAR_CART,
        IntentType.SELECT_RECOMMENDATION,
        IntentType.SEARCH_FOOD,
        IntentType.RECOMMEND_FOOD,
        IntentType.REFINE_SEARCH,
        IntentType.CHANGE_BUDGET,
        IntentType.ASK_CLARIFICATION,
        IntentType.UNKNOWN,
    }
)


def llm_config() -> dict[str, Any] | None:
    return resolve_llm_config()


def agent_mode() -> dict[str, Any]:
    cfg = resolve_llm_config()
    if cfg:
        return {"mode": "hybrid-llm", "provider": cfg["provider"], "model": cfg["model"], "policy": cfg["agent_mode"]}
    s = get_settings()
    return {"mode": "deterministic", "provider": "local", "model": "planner-v3", "policy": s.genie_agent_mode}


def words(s: str) -> list[str]:
    return re.findall("[a-z]+", s)


def parse_number(s: str) -> int | None:
    return extract_quantity(s)


def _normalize_text(text: str) -> str:
    return normalize_hinglish_turn(text)


def _summarize_tool_result(name: str, res: dict[str, Any]) -> str:
    if name == "search_restaurants":
        rs = res.get("restaurants", [])
        n_dishes = sum(len(r.get("dishes", [])) for r in rs)
        return f"{len(rs)} kitchens · {n_dishes} dishes"
    if name == "get_menu":
        return f"{res.get('name', 'menu')} · {len(res.get('dishes', []))} safe dishes"
    if name in ("add_to_cart", "view_cart"):
        cnt = sum(i.get("quantity", 0) for i in res.get("items", []))
        return f"{cnt} item{'s' if cnt != 1 else ''} · ₹{res.get('total', 0)}"
    if name == "preview_order":
        flag = " (2nd confirm required)" if res.get("requires_second_confirmation") else ""
        return f"₹{res.get('total', 0)} · {res.get('eta_minutes', 0)} min{flag}"
    if name == "place_order":
        if res.get("requires_second_confirmation"):
            return "Second confirmation requested"
        o = res.get("order") or {}
        return f"Placed #{o.get('order_id', '')[:8]}"
    if name in ("track_order", "cancel_order"):
        return f"{res.get('status', '').replace('_', ' ').title()}"
    return "ok"


def _is_explicit_yes(text: str) -> bool:
    return classify_confirmation(text).kind == "explicit_yes"


def _sanitize_args(args: dict[str, Any]) -> dict[str, Any]:
    return {
        k: v
        for k, v in args.items()
        if k.lower() not in _REDACTED_KEYS and v is not None
    }


def _format_cart_details(a: dict[str, Any]) -> str:
    items = a.get("items") or []
    lines = [
        f"• {i['quantity']} × {i['name']} — ₹{i['price']} each (Subtotal: ₹{i['price'] * i['quantity']})"
        for i in items
    ]
    header = f"Your cart from {a['restaurant']}:\n" if a.get("restaurant") else "Your cart:\n"
    footer = f"\nTotal: ₹{a['total']}\nEstimated delivery: {a.get('eta_minutes', 0)} minutes"
    return header + "\n".join(lines) + footer


def preview_reply(a: dict[str, Any]) -> dict[str, Any]:
    items = a.get("items") or []
    lines = ", ".join(f"{i['quantity']} × {i['name']}" for i in items)
    warn = (
        " A second yes will be needed because this exceeds your budget or ₹2,000."
        if a.get("requires_second_confirmation")
        else ""
    )
    return {
        "kind": "preview",
        "text": (
            f"Your cart contains {lines} from {a['restaurant']}.\n"
            f"Total: ₹{a['total']}\n"
            f"Estimated delivery: {a['eta_minutes']} minutes.{warn}\n"
            "Would you like me to place this order?"
        ),
        "confirmation_id": a["confirmation_id"],
        "cart": a,
    }


def ask(t: str) -> dict[str, Any]:
    return {"kind": "clarify", "text": t}


def refuse(t: str) -> dict[str, Any]:
    return {"kind": "refuse", "text": t}


def offer(prompt: str, request: str) -> dict[str, Any]:
    save_planner_state(alternative=request)
    return ask(prompt)


def remember(f: dict[str, Any]) -> None:
    save_planner_state(filters=f)


def _safety_only_constraints(saved: OrderConstraints) -> OrderConstraints:
    """Retain ONLY conversation-level safety restrictions (never search budget/spice/ETA/cuisine)."""
    return OrderConstraints(
        excluded_allergens=list(saved.excluded_allergens),
        unsupported_exclusions=list(saved.unsupported_exclusions),
        sources={
            k: v
            for k, v in saved.sources.items()
            if k in ("excluded_allergens", "unsupported_exclusions")
        },
    )


def _merge_safety_filters(saved: OrderConstraints, profile: dict[str, Any]) -> dict[str, Any]:
    """Build filters dict preserving only conversation-level allergen/unsupported safety rules."""
    safety = _safety_only_constraints(saved)
    return safety.to_filters_dict()


def _explain_unavailable_dish(p: dict[str, Any], terms: list[str], rest_id: str = "") -> str | None:
    """If the user asked for a specific dish that exists in the city but violates rules, explain why."""
    if not terms:
        return None
    matches = []
    for d in D.values():
        r = R[d["restaurant_id"]]
        if r["city"] != p["city"]:
            continue
        if rest_id and r["id"] != rest_id:
            continue
        d_norm = normalize_dish_text(d["name"])
        if all(w in d_norm.split() or w in words(d["name"].lower()) for w in terms):
            reason = conflict_reason(p, d)
            if reason:
                matches.append(reason)
    return matches[0] if matches else None


def _detect_edit_target(t: str, items: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, bool]:
    """Identify which cart line an edit refers to using DishIndex first, then VOCAB fallback."""
    if not items:
        return None, False
    head = re.split(r" for | with | to ", t)[0]
    dres = DISH_INDEX.resolve(head, cart_items=items, allow_fuzzy_in_context=False, search_catalogue=False)
    if dres.status == "exact" and dres.matches:
        if len(dres.matches) == 1:
            return dres.matches[0], False
        return None, True
    if dres.status == "ambiguous":
        return None, True
    targets = [
        i
        for i in items
        if any(w in words(i["name"].lower()) for w in words(head) if w in VOCAB)
    ]
    if len(targets) == 1:
        return targets[0], False
    if len(items) == 1 and not (set(words(head)) & VOCAB):
        return items[0], False
    return None, True


def _format_violation_refusal(v_res, *, cart_preserved: bool = False) -> str:
    reasons = "; ".join(v_res.messages()[:2])
    if cart_preserved:
        return (
            f"{reasons} Your cart was not modified and checkout is blocked until you adjust or remove conflicting items."
        )
    return f"{reasons} Nothing was added."


def _validate_proposed_qty(
    items: list[dict[str, Any]],
    target_line: dict[str, Any],
    new_qty: int,
    profile: dict[str, Any],
    merged: OrderConstraints,
):
    proposed: list[dict[str, Any]] = []
    for item in items:
        if item["id"] == target_line["id"]:
            if new_qty > 0:
                copy_item = dict(item)
                copy_item["quantity"] = new_qty
                copy_item["line_total"] = int(item["price"]) * new_qty
                proposed.append(copy_item)
        else:
            proposed.append(dict(item))
    return validate_cart_mutation(proposed, R, profile, merged)


def wants_options(t: str) -> bool:
    return bool(
        re.search(r"\b(?:suggest|recommendations?|suggestions?)\b", t)
        or (re.match(r"^(?:please )?(?:show|list|find)\b", t) and not re.search(r"\b(cart|order|status)\b", t))
        or re.match(r"^i (?:want|need) (?:a |some )?(?:vegetarian |veg |jain |spicy |mild |light )*(?:food|meal|options)\b", t)
        or re.search(r"\b(?:change|set|update|raise|lower|increase|reduce) (?:my |the )?budget\b", t)
    )


def _format_order_items_brief(order: dict[str, Any]) -> str:
    return ", ".join(f"{i['quantity']}× {i['name']}" for i in order.get("items", []))


def _status_cancel_explanation(order: dict[str, Any]) -> str:
    oid = order["order_id"]
    status = order["status"]
    dish_summary = _format_order_items_brief(order) or "food"
    if status == "CANCELLED":
        return f"Order {oid} ({dish_summary}) was already cancelled."
    if status == "DELIVERED":
        return f"Your {dish_summary} order ({oid}) has already been delivered, so it cannot be cancelled."
    if status == "OUT_FOR_DELIVERY":
        return f"Your {dish_summary} order ({oid}) is already out for delivery, so cancellation is no longer available."
    if status == "PREPARING":
        return (
            f"Your {dish_summary} order ({oid}) is currently being prepared. "
            "The restaurant has started preparing your food, so cancellation is no longer available."
        )
    return f"Order {oid} ({dish_summary}) cannot be cancelled in status {status.replace('_', ' ').title()}."


def _matches_order_item(subject: str, item: dict[str, Any]) -> bool:
    """Recognize full dish names, compact spellings and whole words such as 'dosa'."""
    name = item["name"]
    term = normalize_dish_text(subject)
    if not term:
        return False
    if compact_key(subject) in (compact_key(name), compact_key(base_dish_name(name))):
        return True
    return f" {term} " in f" {normalize_dish_text(base_dish_name(name))} "


def _cancel_subject(raw: str) -> str:
    """Keep unknown target words. An unrecognized dish must not become a generic cancellation."""
    text, _ = normalize_user_text(raw)
    text = re.sub(r"\b(?:can you|could you|would you|will you|i want to|i need to|i would like to|i ordered|i dont want|i don't want|is it possible to|can i|could i|may i|how do i|how to)\b", " ", text)
    text = re.sub(r"\b(?:please|cancel|stop|my|this|that|it|the|entire|whole|current|latest|last|previous|active|order|delivery|food|meal|anymore|now|immediately|asap|mera|karo|kar|do|kardo)\b", " ", text)
    return " ".join(text.split())


def _cancel_prompt(order, text):
    return {**ask(text), "order": order, "cancel_target": order["order_id"]}


async def _confirm_cancellation(target, call):
    live = await call("track_order", order_id=target)
    if live["order_id"] != target:
        return refuse("Order mismatch. Nothing was cancelled.")
    if live["status"] not in ("PLACED", "ACCEPTED"):
        return {"kind": "status", "order": live, "text": _status_cancel_explanation(live)}
    cancelled = await call("cancel_order", order_id=target)
    return {"kind": "status", "order": cancelled,
            "text": f"Order {target} · {_format_order_items_brief(cancelled)} · Cancelled"}


async def _handle_cancel_order(
    raw_text: str,
    intent_res: IntentResult,
    call,
) -> dict[str, Any]:
    """Handle natural-language order cancellation with full safety & lifecycle checks."""
    # 1. Negative cancellation instruction ("don't cancel my order", "keep my order")
    negative = re.search(r"\b(?:not|never|don['’]?t|nahi|mat)\b", raw_text, re.I)
    unwanted = re.fullmatch(r"i don['’]?t want (?:this|my|the) order anymore[.! ]*", raw_text, re.I)
    if intent_res.is_negative_cancel or (negative and not unwanted):
        return {
            "kind": "status",
            "text": "Okay, I will not cancel your order. Your order remains active.",
        }

    if any(c.isalpha() and not c.isascii() for c in raw_text):
        return ask("I couldn't verify the dish name. Please specify the order ID. Nothing was cancelled.")
    if re.search(r"\b(?:if|unless|when|once|until|provided|assuming|otherwise|agar|only when)\b", raw_text, re.I):
        return ask("I can't monitor that condition or schedule a cancellation. No order changed. Say “track order” to check delivery status.")
    orders = list_orders(limit=30)
    if not orders:
        return ask("You don't have any orders to cancel.")

    order_id_req = intent_res.entities.order_id
    order_idx_req = intent_res.entities.order_index
    # A dish reference must match the whole user-supplied subject, including
    # modifiers. Never turn a failed dish lookup into "cancel the latest".
    subject = _cancel_subject(raw_text)
    named_dish = None
    if order_id_req:
        # Normalize only the surrounding words. IDs can contain repeated letters.
        words_without_id = re.sub(re.escape(order_id_req), "", raw_text, flags=re.I)
        if _cancel_subject(words_without_id).strip(" #") not in ("", "id"):
            return refuse("Please give the order ID alone. Nothing was cancelled.")
        matches = [o for o in orders if o["order_id"].lower().startswith(order_id_req.lower())]
        if not matches:
            return refuse(f"I couldn't find order #{order_id_req} in your account. Nothing was cancelled.")
        if len(matches) != 1:
            return ask("Several orders match. Please give the full order ID.")
        target = matches[0]
    elif order_idx_req is not None:
        if subject and not re.fullmatch(r"(?:first|second|third|fourth|fifth|most recent|\d+(?:st|nd|rd|th)?)", subject):
            return refuse("Please give the exact order ID. Nothing was cancelled.")
        if not 0 <= order_idx_req < len(orders):
            return refuse(f"I couldn't find order #{order_idx_req + 1} in your account. Nothing was cancelled.")
        target = orders[order_idx_req]
    else:
        if intent_res.is_cancel_question and re.fullmatch(
                r"(?:is |am i able to |will i be able to |would i be able to )?(?:cancellable|cancellation (?:possible|allowed|available|policy|window))?", subject):
            subject = ""
        named_dish = subject or None
        matches = [o for o in orders if not subject or any(_matches_order_item(subject, i) for i in o["items"])]
        if not matches:
            return refuse("I couldn't match that dish to an order. Please give the order ID. Nothing was cancelled.")
        active = [o for o in matches if o["status"] not in ("CANCELLED", "DELIVERED")]
        if len(active) > 1:
            choices = ", ".join(f"#{o['order_id'][:8]} ({o['restaurant']}, ₹{o['total']})" for o in active[:4])
            return ask(f"You have multiple active orders: {choices}. Which order ID should I cancel?")
        target = (active or matches)[0]

    # Partial cancellation protection: multi-item order when user named only one dish
    if named_dish and sum(i["quantity"] for i in target["items"]) > 1:
        # Fetch live status first via MCP track_order
        live_o = await call("track_order", order_id=target["order_id"])
        if live_o["status"] in ("PLACED", "ACCEPTED"):
            all_names = _format_order_items_brief(live_o)
            return _cancel_prompt(live_o,
                f"Partial cancellation is not supported for individual items. "
                f"Order {live_o['order_id']} contains {all_names}. "
                f"Would you like me to cancel the entire order instead?"
            )
        return {
            "kind": "status",
            "order": live_o,
            "text": _status_cancel_explanation(live_o),
        }

    # Fetch live authoritative status via MCP track_order
    live_o = await call("track_order", order_id=target["order_id"])

    # Eligibility question ("can I cancel my order?") — NEVER cancel!
    if intent_res.is_cancel_question:
        if live_o["status"] in ("PLACED", "ACCEPTED"):
            return {
                "kind": "clarify",
                "order": live_o,
                "cancel_target": live_o["order_id"],
                "text": (
                    f"Yes, your {_format_order_items_brief(live_o)} order ({live_o['order_id']}) "
                    f"is currently {live_o['status'].replace('_', ' ').title()} and can still be cancelled. "
                    "Would you like me to cancel it?"
                ),
            }
        return {
            "kind": "status",
            "order": live_o,
            "text": _status_cancel_explanation(live_o),
        }

    # Enforce existing cancellation policy: PLACED and ACCEPTED only
    if live_o["status"] not in ("PLACED", "ACCEPTED"):
        return {
            "kind": "status",
            "order": live_o,
            "text": _status_cancel_explanation(live_o),
        }

    cancelled = await call("cancel_order", order_id=live_o["order_id"])
    return {
        "kind": "status",
        "order": cancelled,
        "text": (
            f"Your {_format_order_items_brief(cancelled)} order ({cancelled['order_id']}) has been cancelled."
        ),
    }


async def _handle_preview_order(
    raw_text: str,
    a: dict[str, Any],
    call,
) -> dict[str, Any]:
    """Handle checkout/preview strictly with view_cart + preview_order (never search/add!)."""
    items = a.get("items") or []
    if not items:
        orders = list_orders(limit=1)
        if orders and orders[0]["status"] != "CANCELLED":
            o = orders[0]
            return {
                "kind": "status",
                "order": o,
                "text": (
                    "Your cart is currently empty because your order has already been placed.\n"
                    f"Latest order: {_format_order_items_brief(o)}\n"
                    f"Order total: ₹{o['total']}\n"
                    f"Current status: {o['status'].replace('_', ' ').title()}."
                ),
            }
        return ask("Your cart is empty. Would you like me to suggest something?")

    # If the user named a specific dish during checkout, validate it strictly against cart items
    # (NO fuzzy substitution allowed during checkout!).
    mentioned_in_cart = DISH_INDEX.resolve(
        raw_text,
        cart_items=items,
        allow_fuzzy_in_context=False,
        search_catalogue=False,
    )
    mentioned_in_cat = None
    if mentioned_in_cart.status == "not_found":
        cat_hit = DISH_INDEX.extract_dish_mention(raw_text, allow_fuzzy=False)
        if cat_hit.status == "exact" and cat_hit.base_name:
            mentioned_in_cat = cat_hit

    if mentioned_in_cat is not None:
        cart_names = ", ".join(f"{i['quantity']} × {i['name']}" for i in items)
        return ask(
            f"Your cart currently contains {cart_names}, not {mentioned_in_cat.base_name}. "
            f"Would you like me to add {mentioned_in_cat.base_name} or check out your current cart?"
        )

    if mentioned_in_cart.status == "exact" and mentioned_in_cart.base_name and len(items) > 1:
        distinct_in_cart = {compact_key(base_dish_name(i["name"])) for i in items}
        if len(distinct_in_cart) > 1:
            cart_names = ", ".join(f"{i['quantity']} × {i['name']}" for i in items)
            return ask(
                f"Your cart has multiple items ({cart_names}). "
                f"Would you like to check out the complete cart or remove the other items first?"
            )

    if not a.get("can_checkout", True):
        return refuse(
            "; ".join(a.get("conflicts") or ["Cart has conflicts."])
            + " Remove or replace conflicting items before checkout."
        )
    return preview_reply(await call("preview_order"))


async def _handle_view_cart(a: dict[str, Any], call) -> dict[str, Any]:
    """Read-only cart display with post-order contextual awareness."""
    items = a.get("items") or []
    if items:
        details = _format_cart_details(a)
        conflicts = " ".join(a.get("conflicts") or [])
        text = f"{details}\n{conflicts}".strip() if conflicts else details
        return {**ask(text), "cart": a}

    # Cart is empty — check whether an order has already been placed
    orders = list_orders(limit=1)
    if orders and orders[0]["status"] != "CANCELLED":
        o = await call("track_order", order_id=orders[0]["order_id"])
        return {
            "kind": "status",
            "order": o,
            "cart": a,
            "text": (
                "Your cart is currently empty because your order has already been placed.\n\n"
                f"Latest order: {_format_order_items_brief(o)}\n"
                f"Order total: ₹{o['total']}\n"
                f"Current status: {o['status'].replace('_', ' ').title()}."
            ),
        }
    return {
        **ask("Your cart is empty. Would you like me to suggest something?"),
        "cart": a,
    }


def _extract_search_terms(raw_text: str, normalized_t: str) -> list[str]:
    """Extract canonical search tokens using DishIndex first, then VOCAB fallback."""
    dres = DISH_INDEX.extract_dish_mention(raw_text, allow_fuzzy=True, fuzzy_threshold=0.86)
    if dres.status == "exact" and dres.base_name:
        tokens = [w for w in normalize_dish_text(dres.base_name).split() if len(w) >= 2]
        if tokens:
            return tokens
    terms = [w for w in words(normalized_t) if w in VOCAB and w not in ("peanut", "peanuts")]
    return terms


def _matches_terms(dish_name: str, terms: list[str]) -> bool:
    if not terms:
        return True
    d_norm_toks = set(normalize_dish_text(dish_name).split()) | set(words(dish_name.lower()))
    return all(w in d_norm_toks for w in terms)


async def plan(
    text: str,
    key: str | None,
    call,
    *,
    intent_result: IntentResult | None = None,
) -> dict[str, Any]:
    raw_text = text
    st = get_planner_state()
    p = st["profile"]
    old_filters = st["filters"]
    saved = OrderConstraints.from_filters_dict(old_filters)
    alternative = st["alternative"]
    context = st["context"]

    if alternative is not None:
        save_planner_state(alternative=None)

    conf = classify_confirmation(raw_text)
    t = _normalize_text(raw_text)

    if alternative and not key and conf.kind == "explicit_yes":
        raw_text = alternative
        t = _normalize_text(alternative)
        conf = classify_confirmation(t)
        intent_result = None

    # ── STEP 0: Pure explicit confirmation / refusal ──
    if conf.kind == "explicit_yes":
        if not key:
            # Check if an order was already placed so repeated "yes" is handled cleanly
            orders = list_orders(limit=1)
            if orders and orders[0]["status"] not in ("CANCELLED", "DELIVERED"):
                return {
                    "kind": "status",
                    "order": orders[0],
                    "text": (
                        f"Your order ({orders[0]['order_id']}) is already placed "
                        f"({orders[0]['status'].replace('_', ' ').title()}). Would you like to order something else?"
                    ),
                }
            return ask("Which meal should I preview first?")
        v = await call("place_order", confirmation_id=key)
        if v["requires_second_confirmation"]:
            return {
                "kind": "again",
                "text": v["message"],
                "confirmation_id": v["confirmation_id"],
            }
        o = v["order"]
        # Preserve conversation-level allergen/safety restrictions while clearing purchased search state
        safety_filters = _merge_safety_filters(saved, p)
        save_planner_state(
            filters=safety_filters,
            context={"last_completed_order_id": o["order_id"], "active_order_id": o["order_id"]},
        )
        return {
            "kind": "ordered",
            "order": o,
            "text": f"Order {o['order_id']} placed for ₹{o['total']}. I’ll keep you updated.",
        }

    if conf.kind == "explicit_no":
        # If there is NO pending confirmation and an active order exists, bare "cancel" means
        # CANCEL_ORDER (not DECLINE_ORDER for an unplaced checkout!).
        if key is None and t in ("cancel", "stop"):
            recent = list_orders(limit=5)
            latest_ord = recent[0] if recent else None
            if latest_ord is not None:
                cancel_res = route_intent(
                    raw_text,
                    profile=p,
                    active_order=latest_ord,
                    pending_confirmation=False,
                    dish_index=DISH_INDEX,
                    cuisines=ALL_CUISINES,
                )
                if cancel_res.intent == IntentType.CANCEL_ORDER:
                    return await _handle_cancel_order(
                        raw_text,
                        cancel_res,
                        lambda n, **kw: call(n, **kw) if is_tool_allowed(IntentType.CANCEL_ORDER, n) else (_ for _ in ()).throw(ValueError(f"Blocked tool {n}")),
                    )
        save_planner_state(clear_pending=True)
        return {"kind": "declined", "text": "No order placed. Your cart is saved."}

    # Conditional confirmation ("yes, but make it two", "yes, without dairy")
    effective_text = raw_text
    if conf.kind == "conditional_yes":
        save_planner_state(clear_pending=True)
        key = None
        effective_text = conf.remainder_text
        t = _normalize_text(effective_text)
        intent_result = None

    # ── STEP 1: Location / city check BEFORE touching any persisted state or calling tools! ──
    req_city, city_supported = detect_requested_city(effective_text)
    if req_city is not None and (not city_supported or req_city != p["city"]):
        if not city_supported:
            return refuse(
                f"Sorry, Twiggy currently delivers only in {_SUPPORTED_CITY_NAMES}. "
                f"Your delivery city remains {p['city']} and no filters or cart items were changed."
            )
        return ask(
            f"Your delivery city is {p['city']}. Change your profile to {req_city} to search there. "
            "Your current search settings and cart were not changed."
        )

    # Check greeting / help (ZERO MCP tool calls!)
    if t in ("hi", "hello", "hey", "namaste", "help", "what can you do"):
        return ask(
            f"Hi! I can find {p['diet']} meals in {p['city']} under your ₹{p['budget']} budget. What are you craving?"
        )

    # ── STEP 2: Order management intents BEFORE view_cart (saves unnecessary tool calls!) ──
    active_orders = list_orders(limit=5)
    latest_order = active_orders[0] if active_orders else None
    pre_intent = intent_result or route_intent(
        effective_text,
        profile=p,
        recommendations=context.get("suggestions"),
        pending_confirmation=bool(key),
        active_order=latest_order,
        active_constraints=saved,
        dish_index=DISH_INDEX,
        cuisines=ALL_CUISINES,
    )

    def _guarded(active_i: IntentType):
        async def _w(name: str, **args: Any):
            if not is_tool_allowed(active_i, name):
                raise ValueError(f"Tool '{name}' is blocked by intent policy for {active_i.value}.")
            return await call(name, **args)
        return _w

    if pre_intent.intent == IntentType.CANCEL_ORDER:
        return await _handle_cancel_order(effective_text, pre_intent, _guarded(IntentType.CANCEL_ORDER))

    if pre_intent.intent == IntentType.ASK_CLARIFICATION and pre_intent.is_fuzzy_intent:
        return ask("Did you mean to cancel an order? Please confirm the order ID or dish you'd like to cancel.")

    if pre_intent.intent == IntentType.VIEW_ORDER_HISTORY:
        orders = list_orders(limit=10)
        if not orders:
            return ask("You don't have any past orders yet. Would you like me to suggest something?")
        lines = [
            f"• #{o['order_id'][:8]} — {o['restaurant']} ({_format_order_items_brief(o)}) · ₹{o['total']} · {o['status'].replace('_', ' ').title()}"
            for o in orders[:5]
        ]
        return {"kind": "status", "orders": orders[:5], "text": "Your recent orders:\n" + "\n".join(lines)}

    if pre_intent.intent == IntentType.TRACK_ORDER:
        gcall = _guarded(IntentType.TRACK_ORDER)
        order_id_req = pre_intent.entities.order_id
        if order_id_req:
            matched = [o for o in active_orders if o["order_id"].lower().startswith(order_id_req.lower())]
            o = await gcall("track_order", order_id=matched[0]["order_id"]) if matched else await gcall("track_order", order_id=order_id_req)
        else:
            o = await gcall("track_order")
        return {
            "kind": "status",
            "order": o,
            "text": (
                f"Order {o['order_id']} ({_format_order_items_brief(o)}) from {o['restaurant']} · "
                f"₹{o['total']} · {o['status'].replace('_', ' ').title()} · ETA {o['eta_minutes']} min."
            ),
        }

    # Load cart safely for cart/checkout/search context (read-only)
    a = await call("view_cart")
    items = a["items"]

    # Re-classify with live cart items when not already resolved
    intent_result = route_intent(
        effective_text,
        profile=p,
        cart_items=items,
        recommendations=context.get("suggestions"),
        pending_confirmation=bool(key),
        active_order=latest_order,
        active_constraints=saved,
        dish_index=DISH_INDEX,
        cuisines=ALL_CUISINES,
    )

    # ── STEP 3: Cart read & checkout preview (strictly permission-gated!) ──
    if intent_result.intent == IntentType.VIEW_CART or CART_READ.search(t) or t in ("cart", "my cart", "whats in my cart", "what's in my cart"):
        return await _handle_view_cart(a, _guarded(IntentType.VIEW_CART))

    if intent_result.intent == IntentType.PREVIEW_ORDER or t in ("preview", "checkout", "order now"):
        return await _handle_preview_order(effective_text, a, _guarded(IntentType.PREVIEW_ORDER))

    if intent_result.intent == IntentType.CLEAR_CART or t in ("clear cart", "empty cart", "remove all", "start over"):
        for i in items:
            await call("add_to_cart", dish_id=i["id"], quantity=0, mode="set")
        # Clear search filters & cart state, preserving profile floor (and resetting conversation filters cleanly)
        save_planner_state(filters={}, context={})
        return {"kind": "cleared", "text": "Cart cleared."}

    # Pending quantity clarification resumption ("make it two" -> "masala dosa")
    pending_action = context.get("pending_action") or {}
    if pending_action.get("operation") == "set_quantity" and pending_action.get("missing_field") == "target_dish":
        pend_q = pending_action.get("quantity")
        dres_pend = DISH_INDEX.extract_dish_mention(effective_text, allow_fuzzy=True)
        if pend_q and (dres_pend.status == "exact" or any(w in VOCAB for w in words(t))):
            effective_text = f"{pend_q} {effective_text}"
            t = _normalize_text(effective_text)
            context = {k: v for k, v in context.items() if k != "pending_action"}
            save_planner_state(context=context)

    # ── STEP 4: Extract & merge constraints BEFORE any cart action or early return ──
    is_edit_verb = t.startswith(
        ("make it", "set to", "double it", "remove", "swap", "replace", "change", "less spicy", "reduce", "decrease")
    )
    active_line_hint: dict[str, Any] | None = None
    if items:
        if is_edit_verb:
            active_line_hint, _ = _detect_edit_target(t, items)
        elif len(items) == 1:
            active_line_hint = items[0]

    extracted, c_meta = extract_turn_constraints(
        t,
        active_line=active_line_hint,
        cuisines=ALL_CUISINES,
    )

    wants_browse_text = wants_options(t)
    is_pure_cart_budget_update = (
        bool(items)
        and intent_result.intent == IntentType.CHANGE_BUDGET
        and not intent_result.is_alternative_request
        and not re.search(r"\b(?:suggest|recommend|show|find|list|options?|something\s+else|something\s+different)\b", t)
    )
    browse = (
        (wants_browse_text and not is_pure_cart_budget_update)
        or intent_result.is_alternative_request
        or intent_result.intent in (
            IntentType.SEARCH_FOOD,
            IntentType.RECOMMEND_FOOD,
        )
        or (intent_result.intent == IntentType.CHANGE_BUDGET and not is_pure_cart_budget_update)
    )
    # Determine whether this is a fresh search (no active cart) vs a refinement while a cart is active.
    # Rejected location searches never save state, so a subsequent valid search starts fresh.
    # When a cart IS already active, stricter saved spending caps persist until explicitly revised
    # ("change my budget to ₹X"), preserving the START_HERE / test_hyderabad_replay contract.
    is_explicit_budget_change = intent_result.intent == IntentType.CHANGE_BUDGET or bool(c_meta.get("budget_revised"))
    is_fresh_search = bool(
        browse
        and not items
        and not is_explicit_budget_change
        and intent_result.intent != IntentType.REFINE_SEARCH
        and (
            not context.get("suggestions")
            or extracted.max_total is not None
            or extracted.min_spice is not None
            or extracted.max_spice is not None
            or extracted.cuisine is not None
            or intent_result.is_fresh_search
        )
    )
    # Preserve conversation-level safety rules (allergens/unsupported exclusions) ALWAYS.
    # For a fresh search, do NOT leak stale budget/spice/ETA/cuisine from prior searches.
    if is_fresh_search:
        base_constraints = _safety_only_constraints(saved)
    elif items or context.get("collecting_requirements") or context.get("suggestions") or context.get("searched"):
        base_constraints = saved
    else:
        base_constraints = _safety_only_constraints(saved)

    merged = merge_constraints(
        p,
        base_constraints,
        extracted,
        meta=c_meta,
        is_fresh_search=is_fresh_search,
    )

    if browse or c_meta["has_new_constraint"]:
        # Invalidate old approvals; preserve rejected_dish_ids and last_completed_order_id
        preserved_ctx = {
            k: v
            for k, v in context.items()
            if k in ("rejected_dish_ids", "last_completed_order_id", "active_order_id")
        }
        preserved_ctx["searched"] = True
        save_planner_state(context=preserved_ctx, clear_pending=True)

    # Clarification requests (e.g., trying to drop a saved allergy)
    if merged.needs_clarification:
        save_planner_state(clear_pending=True)
        return ask(merged.needs_clarification)

    # Contradictions (e.g., nonveg on veg profile, contradictory budget/spice)
    if merged.contradictions:
        save_planner_state(clear_pending=True)
        return refuse(f"{merged.contradictions[0]} Nothing was changed.")

    # Removal is always permitted for safe cart recovery
    if t.startswith("remove"):
        if not items:
            return ask("Which dish should I remove?")
        line, ambiguous = _detect_edit_target(t, items)
        if ambiguous or line is None:
            return ask("Which cart item should I remove?")
        res_cart = await call("add_to_cart", dish_id=line["id"], quantity=0, mode="set")
        if not res_cart["items"]:
            save_planner_state(filters=_merge_safety_filters(merged, p), context={})
            return {"kind": "cleared", "text": "Cart cleared."}
        return preview_reply(await call("preview_order"))

    # Block unsupported/unverifiable exclusions before modifying anything
    if merged.unsupported_exclusions:
        persist_active_constraints(merged, clear_pending=True)
        return refuse(
            "I can’t verify that exclusion from the available ingredient labels. Nothing added."
        )

    # Pure allergy update without dish/search
    if intent_result.intent == IntentType.ALLERGY_UPDATE:
        persist_active_constraints(merged, clear_pending=True)
        if items:
            v_curr = validate_cart_mutation(items, R, p, merged)
            if not v_curr.allowed:
                return refuse(_format_violation_refusal(v_curr, cart_preserved=True))
        excl_str = ", ".join(merged.excluded_allergens)
        return ask(f"Noted — I'll exclude {excl_str} for this conversation. What would you like to search for?")

    # Reference resolution from previous recommendations ("the first one", "cheapest", "fastest")
    if not browse and not context.get("suggestions") and re.search(r"\b(?:cheapest|fastest|first one|second one|third one)\b", t) and not any(w in VOCAB for w in words(t)):
        return ask("There are no current matches to select. Please request new options. Nothing added.")

    if not browse and context.get("suggestions"):
        chosen = resolve_reference(t, context["suggestions"])
        if chosen is not None:
            # Explicit cheapest selection uses exact tie-breaker (price, eta_minutes, -rating, id)
            if re.search(r"\b(?:cheapest|lowest price)\b", t):
                cheapest_pick = select_cheapest_item(context["suggestions"])
                if cheapest_pick is not None:
                    chosen = cheapest_pick
            live_d = D.get(chosen["id"])
            if live_d is None:
                return refuse("That recommendation is no longer available. Let me check fresh options.")
            live_item = dish_model(p, live_d, 1).model_dump()
            replace_id = None
            if context.get("replacement") and re.search(r"\b(?:replace|swap)\b", t):
                if len(items) != 1 or items[0]["id"] != context["replacement"]:
                    return ask("Your cart changed. Please request new options.")
                replace_id = items[0]["id"]
            v_sugg = validate_cart_mutation(
                [live_item] if replace_id else items + [live_item],
                R,
                p,
                merged,
            )
            if not v_sugg.allowed:
                return refuse(_format_violation_refusal(v_sugg))
            persist_active_constraints(merged, clear_pending=True)
            await call("add_to_cart", dish_id=chosen["id"], quantity=1, max_total=merged.max_total, replace_id=replace_id)
            save_planner_state(
                context={
                    "selected_dish_id": chosen["id"],
                    "rejected_dish_ids": context.get("rejected_dish_ids", []),
                    "last_completed_order_id": context.get("last_completed_order_id"),
                }
            )
            return preview_reply(await call("preview_order"))

    # Weather / time-of-day suggestions
    weather_request = re.search(r"\b(what should i eat|weather|right now|rainy|hot outside)\b", t)
    if weather_request and (old_filters or c_meta["has_new_constraint"]):
        browse = True
    if weather_request and not browse and not any(w in VOCAB for w in words(t)):
        lat, lng = (p["lat"], p["lng"]) if p["lat"] is not None else CENTERS[p["city"]]
        save_planner_state(context={"searched": True}, clear_pending=True)
        wx = await fetch_weather(p["city"], lat, lng)
        res = suggest_dishes(p, R, D, wx, eligible, dish_model, limit=3)
        if not res["suggestions"]:
            return refuse("No matching open kitchens are available right now.")
        save_planner_state(context={"suggestions": res["suggestions"]})
        names = ", ".join(
            f"{idx+1}) {s['name']} (₹{s['price']}, {s['restaurant_name']})"
            for idx, s in enumerate(res["suggestions"])
        )
        return {**ask(f"{res['headline']}: {names}. Which one should I add?"), "recommendations": res["suggestions"]}

    # ── STEP 5: Search / recommend / budget-change browsing ──
    if browse:
        # Track rejected/previously shown IDs when user asks for "something else" / "something different"
        rejected_ids = list(context.get("rejected_dish_ids") or [])
        if intent_result.is_alternative_request or re.search(r"\b(?:something else|something different)\b", t):
            for prev_rec in context.get("suggestions") or []:
                if prev_rec.get("id") and prev_rec["id"] not in rejected_ids:
                    rejected_ids.append(prev_rec["id"])
            for ci in items:
                if ci.get("id") and ci["id"] not in rejected_ids:
                    rejected_ids.append(ci["id"])

        s_terms = _extract_search_terms(effective_text, t)
        s_kwargs = merged.to_search_kwargs()
        if merged.max_total is not None:
            s_kwargs["max_price"] = merged.max_total
        if merged.max_unit_price is not None:
            s_kwargs["max_price"] = min(s_kwargs.get("max_price", merged.max_unit_price), merged.max_unit_price)
        if merged.cuisine:
            s_kwargs["cuisine"] = merged.cuisine
        data = await call("search_restaurants", query=" ".join(s_terms), **s_kwargs)
        cands = [
            {**d, "restaurant_name": r["name"], "restaurant_rating": r["rating"], "cuisine": r["cuisine"]}
            for r in data["restaurants"]
            for d in r["dishes"]
            if _matches_terms(d["name"], s_terms)
        ]
        recs = rank_recommendations(
            cands,
            profile=p,
            query_terms=s_terms,
            pref_summary=preference_summary(),
            excluded_ids=rejected_ids if (intent_result.is_alternative_request or "something else" in t or "something different" in t) else None,
            prefer_variety=True,
            limit=3,
        )
        # Ensure the absolute cheapest valid candidate (with ETA tie-breaker) is always visible in recs
        if cands:
            cheapest = select_cheapest_item([c for c in cands if c["id"] not in set(rejected_ids)] or cands)
            if cheapest and recs and cheapest["price"] < min(d["price"] for d in recs):
                recs[-1] = {**cheapest, "reason": "Lowest price"}
        if not recs:
            # Clear stale recommendations when search returns zero matches!
            save_planner_state(
                filters=merged.to_filters_dict(),
                context={"searched": True, "suggestions": [], "rejected_dish_ids": rejected_ids},
                clear_pending=True,
            )
            return refuse("No matching open kitchens fit those filters right now. Nothing was added.")
        save_planner_state(
            filters=merged.to_filters_dict(),
            context={
                "suggestions": recs,
                "last_price": recs[0]["price"],
                "cuisine": merged.cuisine,
                "replacement": items[0]["id"] if len(items) == 1 else None,
                "rejected_dish_ids": rejected_ids,
                "last_completed_order_id": context.get("last_completed_order_id"),
            },
        )
        lines = ", ".join(
            f"{idx+1}) {r['name']} from {r['restaurant_name']} (₹{r['price']}, {r['eta_minutes']} min)"
            for idx, r in enumerate(recs)
        )
        prompt = "Which one would you like?"
        if merged.max_total is not None and extracted.max_total is not None and extracted.max_total > merged.max_total:
            lines += f". Your earlier limit of ₹{merged.max_total} still applies. Say ‘change my budget to ₹{extracted.max_total}’ to raise it"
        if items:
            prompt = f"Your ₹{a['total']} cart is unchanged. These are standalone alternatives."
            if len(items) == 1:
                prompt += " Say ‘replace with the first one’ to switch."
        return {**ask(f"Here are matching options: {lines}. {prompt}"), "recommendations": recs}

    # "something cheaper" / "make it cheaper" / "something faster" comparative follow-up
    if re.search(r"\b(something cheaper|cheaper option|lower price|make it cheaper|cheaper alternative|less expensive)\b", t):
        ref_price = (
            items[0]["price"]
            if len(items) == 1
            else context.get("last_price")
            or (min(s["price"] for s in context["suggestions"]) if context.get("suggestions") else None)
        )
        if ref_price is None:
            return ask("Which dish would you like a cheaper alternative for?")
        s_kwargs = merged.to_search_kwargs()
        s_kwargs["max_price"] = min(x for x in (max(0, int(ref_price) - 1), merged.max_total, merged.max_unit_price) if x is not None)
        if context.get("cuisine") and "cuisine" not in s_kwargs:
            s_kwargs["cuisine"] = context["cuisine"]
        data = await call("search_restaurants", **s_kwargs)
        cands = [
            {**d, "restaurant_name": r["name"], "restaurant_rating": r["rating"], "cuisine": r["cuisine"]}
            for r in data["restaurants"]
            for d in r["dishes"]
        ]
        recs = rank_recommendations(cands, profile=p, pref_summary=preference_summary(), prefer_variety=True, limit=3)
        if not recs:
            save_planner_state(
                filters=merged.to_filters_dict(),
                context={"searched": True, "suggestions": []},
                clear_pending=True,
            )
            return refuse(f"I couldn't find any compatible option cheaper than ₹{ref_price}.")
        save_planner_state(
            filters=merged.to_filters_dict(),
            context={
                "suggestions": recs,
                "last_price": recs[0]["price"],
                "cuisine": s_kwargs.get("cuisine"),
                "replacement": items[0]["id"] if len(items) == 1 else None,
                "rejected_dish_ids": context.get("rejected_dish_ids", []),
            },
        )
        lines = ", ".join(
            f"{idx+1}) {r['name']} from {r['restaurant_name']} (₹{r['price']}, {r['eta_minutes']} min)"
            for idx, r in enumerate(recs)
        )
        return {
            **ask(
                f"Your current selection costs ₹{ref_price}. I found these lower-priced alternatives matching your preferences: {lines}. Which one would you like?"
            ),
            "recommendations": recs,
        }

    # "add one more" / "one more"
    if re.search(r"\b(one more|add another|add one more|plus one)\b", t):
        if len(items) == 1:
            line = items[0]
            new_qty = line["quantity"] + 1
            v_res = _validate_proposed_qty(items, line, new_qty, p, merged)
            if not v_res.allowed:
                if c_meta["has_new_constraint"]:
                    persist_active_constraints(merged, clear_pending=True)
                else:
                    save_planner_state(clear_pending=True)
                return refuse(_format_violation_refusal(v_res, cart_preserved=True))
            if c_meta["has_new_constraint"]:
                persist_active_constraints(merged, clear_pending=True)
            await call("add_to_cart", dish_id=line["id"], quantity=new_qty, mode="set", max_total=merged.max_total)
            return preview_reply(await call("preview_order"))
        return ask("Which cart item would you like one more of?")

    # Preference memory ("my usual" / "my usual from <restaurant>")
    usual_match = re.search(r"\b(my usual|usual|reorder|order my usual|repeat last order)\b(?: from (.+))?", t)
    if usual_match:
        if items:
            return ask("Clear the cart before repeating your last meal? Say “clear cart” to start over.")
        rest_filter = (usual_match.group(2) or "").strip()
        if rest_filter:
            matching = [
                o for o in list_orders(limit=30)
                if o["status"] != "CANCELLED" and rest_filter in o["restaurant"].lower()
            ]
            if not matching:
                return refuse(f"I couldn't find a past order from '{rest_filter}'.")
            o = matching[0]
        else:
            try:
                o = await call("track_order")
            except ValueError:
                return ask("You don't have any past orders yet. What dish or cuisine would you like to try?")
        if o["status"] == "CANCELLED":
            return refuse("Your latest order was cancelled.")
        rebuilt: list[dict[str, Any]] = []
        for i in o["items"]:
            live_d = D.get(i["id"])
            if live_d is None:
                return refuse(f"{i['name']} is no longer available. Nothing added.")
            rebuilt.append(dish_model(p, live_d, i["quantity"]).model_dump())
        v_usual = validate_cart_mutation(rebuilt, R, p, merged)
        if not v_usual.allowed:
            return refuse(_format_violation_refusal(v_usual))
        if c_meta["has_new_constraint"]:
            persist_active_constraints(merged, clear_pending=True)
        for i in o["items"]:
            await call("add_to_cart", dish_id=i["id"], quantity=i["quantity"], max_total=merged.max_total)
        return preview_reply(await call("preview_order"))

    # Cart edits (make it two, set to 3, double it, reduce, swap X for Y, less spicy)
    q = parse_number(t)
    line = None
    if is_edit_verb:
        if not items:
            if q is not None and t.startswith(("make it", "set to")):
                save_planner_state(
                    context={
                        **context,
                        "pending_action": {"operation": "set_quantity", "quantity": q, "missing_field": "target_dish"},
                    }
                )
                return ask(f"Which dish would you like {q} portions of?")
            return ask("Which dish should I start with?")
        line, ambiguous = _detect_edit_target(t, items)
        if ambiguous or line is None:
            return ask("Which cart item should I change?")
        is_qty_edit = (
            (q is not None and t.startswith(("make it", "set to")))
            or t.startswith(("double it", "reduce", "decrease"))
        )
        if is_qty_edit:
            if t.startswith(("reduce", "decrease")):
                n = max(0, line["quantity"] - (q or 1))
            elif t.startswith("double it"):
                n = line["quantity"] * 2
            else:
                n = q
            if n is None:
                return ask("How many portions would you like?")
            if n == 0:
                res_cart = await call("add_to_cart", dish_id=line["id"], quantity=0, mode="set")
                if not res_cart["items"]:
                    save_planner_state(filters=_merge_safety_filters(merged, p), context={})
                    return {"kind": "cleared", "text": "Cart cleared."}
                return preview_reply(await call("preview_order"))
            v_res = _validate_proposed_qty(items, line, n, p, merged)
            if not v_res.allowed:
                if c_meta["has_new_constraint"]:
                    persist_active_constraints(merged, clear_pending=True)
                else:
                    save_planner_state(clear_pending=True)
                return refuse(_format_violation_refusal(v_res, cart_preserved=True))
            if c_meta["has_new_constraint"]:
                persist_active_constraints(merged, clear_pending=True)
            res_cart = await call("add_to_cart", dish_id=line["id"], quantity=n, mode="set", max_total=merged.max_total)
            if not res_cart["items"]:
                save_planner_state(filters=_merge_safety_filters(merged, p), context={})
                return {"kind": "cleared", "text": "Cart cleared."}
            return preview_reply(await call("preview_order"))
        q = line["quantity"]
        t = re.split(r" for | with | to ", t)[-1]
        if t.startswith(("swap", "replace", "change")):
            return ask("What would you like instead?")

    if q == 0:
        return ask("How many portions would you like?")
    q = q or 1

    # ── STEP 6: Unknown intent guard — NEVER mutate cart for unrecognized requests! ──
    # Allow single-word VOCAB dish replies (e.g. "paneer", "dosa") and recommendation selections through.
    has_vocab_match = any(w in VOCAB for w in words(t))
    has_rec_match = bool(
        context.get("suggestions")
        and DISH_INDEX.resolve(effective_text, recommendations=context.get("suggestions"), search_catalogue=False).status == "exact"
    )
    if intent_result.intent == IntentType.UNKNOWN and not has_vocab_match and not has_rec_match:
        save_planner_state(context={**context, "collecting_requirements": True})
        return ask("What dish, cuisine, or budget would you like for this order?")

    f = merged.to_filters_dict()
    avoid = set(merged.excluded_allergens)
    cuisine = merged.cuisine or ""

    named = re.search(r"\bfrom (.+?)(?:,|$)", t)
    if named:
        name = named.group(1).strip()
        found = [
            k
            for k, r in R.items()
            if r["name"].lower() == name and r["city"] == p["city"]
        ]
        if not found:
            if re.search(r"under|without|allerg|avoid|no |minutes", t):
                return ask(
                    "I couldn’t find that restaurant here. Which other restaurant should I check with those limits?"
                )
            return offer(
                "I couldn’t find that restaurant here. May I recommend a meal from another kitchen?",
                t[: named.start()] + " recommend",
            )
        f["restaurant_id"] = found[0]
        merged.restaurant_id = found[0]
        if not R[found[0]]["is_open"]:
            return refuse(f"Restaurant closed: {R[found[0]]['name']} is not accepting orders right now.")
        t = t[: named.start()]

    if items and (not line or len(items) > 1):
        f["restaurant_id"] = items[0]["restaurant_id"]
        merged.restaurant_id = items[0]["restaurant_id"]

    # Check if user named a previously recommended dish before starting a fresh catalogue search
    if not line and context.get("suggestions"):
        rec_hit = DISH_INDEX.resolve(
            effective_text,
            recommendations=context["suggestions"],
            allow_fuzzy=True,
            search_catalogue=False,
        )
        if rec_hit.status == "exact" and rec_hit.matches:
            picked_rec = select_cheapest_item(rec_hit.matches)
            if picked_rec:
                live_d = D.get(picked_rec["id"])
                if live_d:
                    live_item = dish_model(p, live_d, q).model_dump()
                    v_rec = validate_cart_mutation(items + [live_item], R, p, merged)
                    if not v_rec.allowed:
                        return refuse(_format_violation_refusal(v_rec))
                    await call("add_to_cart", dish_id=picked_rec["id"], quantity=q, max_total=merged.max_total)
                    remember(merged.to_filters_dict())
                    save_planner_state(context={"selected_dish_id": picked_rec["id"]})
                    return preview_reply(await call("preview_order"))

    # Use dynamic DishIndex to resolve normalized/compacted/misspelled dish names ("panipuri" -> "Pani Puri")
    terms = _extract_search_terms(effective_text, t)
    if "egg" in words(t) and "egg" not in avoid and "egg" not in terms:
        terms.append("egg")
    if "peanut" in words(t) and "peanut" not in avoid and "peanut" not in terms:
        terms.append("peanut")

    if (
        re.search(r"\b(egg|peanut)s? (fried|chikki|biryani)", t)
        and avoid.intersection({"peanut", "egg"})
        and (("egg" in avoid and "egg" in words(t)) or ("peanut" in avoid and "peanut" in words(t)))
    ):
        return refuse("That ingredient conflicts with your meal filters. Nothing added.")

    # Constraint-only follow-up against existing cart (e.g. "without dairy", "under ₹100")
    if items and not line and not terms and not cuisine and not named and c_meta["has_new_constraint"]:
        v_curr = validate_cart_mutation(items, R, p, merged)
        persist_active_constraints(merged, clear_pending=True)
        if not v_curr.allowed:
            return refuse(_format_violation_refusal(v_curr, cart_preserved=True))
        return preview_reply(await call("preview_order"))

    if not (
        terms
        or cuisine
        or named
        or line
        or merged.max_total is not None
        or merged.max_eta_minutes is not None
        or re.search(
            r"spicy|mild|jain|dinner|lunch|breakfast|vegetarian|usual|recommend|surprise|light|nonveg|snack",
            t,
        )
    ):
        save_planner_state(context={**context, "collecting_requirements": True})
        return ask("What dish or cuisine are you in the mood for?")

    remaining = a["total"] - (line["price"] * line["quantity"] if line else 0)
    hard = merged.max_total
    kwargs = merged.to_search_kwargs()
    if hard is not None:
        kwargs["max_price"] = (hard - remaining) // q
    if merged.max_unit_price is not None:
        unit_cap = merged.max_unit_price
        kwargs["max_price"] = min(kwargs["max_price"], unit_cap) if "max_price" in kwargs else unit_cap
    if cuisine and not named:
        kwargs["cuisine"] = cuisine
    elif named:
        kwargs.pop("cuisine", None)

    data = await call("search_restaurants", query=" ".join(terms), **kwargs)
    options = [
        i
        for r in data["restaurants"]
        for i in r["dishes"]
        if _matches_terms(i["name"], terms)
        and (not line or i["id"] != line["id"])
        and ("nonveg" not in t or i["veg_type"] == "nonveg")
    ]
    if not options:
        save_planner_state(context={"searched": True, "suggestions": []}, clear_pending=True)
        if not items:
            remember(merged.to_filters_dict())
        why = _explain_unavailable_dish(p, terms, merged.restaurant_id or "")
        if why and cuisine != "Desserts":
            return refuse(f"{why} Nothing was added.")
        if cuisine == "Desserts" and not line and not terms:
            return refuse("No open dessert kitchen fits those limits here. Nothing was added.")
        if q > 1 and not line and terms:
            alt = t
            for w in terms:
                alt = re.sub(r"\b" + w + r"\b", "", alt)
            # Clear unavailable dish/cuisine filter when proposing a different dish, keeping safety rules.
            alt_filters = merged.to_filters_dict()
            alt_filters.pop("cuisine", None)
            remember(alt_filters)
            return offer(
                f"No compatible match for {q} portions here. I’ll ask twice above ₹2,000. May I suggest {q} portions of a different dish?",
                f"order {q} " + alt + " recommend",
            )
        return refuse(
            "No matching open kitchen fits your location, diet, allergy and meal filters. I haven’t added anything."
        )

    chosen = min(
        options,
        key=lambda i: (
            remaining + i["price"] * q > p["budget"],
            -i["rating"],
            i["eta_minutes"],
            i["price"],
            i["id"],
        ),
    )

    if line is not None:
        persist_active_constraints(merged, clear_pending=True)
    try:
        await call(
            "add_to_cart",
            dish_id=chosen["id"],
            quantity=q,
            replace_id=line["id"] if line else None,
            max_total=hard,
        )
    except Exception:
        if line is not None:
            save_planner_state(filters=old_filters)
        raise
    remember(merged.to_filters_dict())
    save_planner_state(
        context={
            "selected_dish_id": chosen["id"],
            "rejected_dish_ids": context.get("rejected_dish_ids", []),
            "last_completed_order_id": context.get("last_completed_order_id"),
        }
    )
    return preview_reply(await call("preview_order"))


# ─────────────────────── Optional LLM tool-calling runner ───────────────────────


def _new_turn_state() -> dict[str, Any]:
    return {
        "mutated_cart": False,
        "previewed": False,
        "placed_order": False,
        "cancelled_order": False,
        "uncertain_mutation": False,
        "last_preview": None,
        "last_order": None,
        "again_conf": None,
    }


async def reconcile_after_llm_failure(call_fn, turn_state: dict[str, Any]) -> dict[str, Any] | None:
    """Safely reconcile persisted state after a mid-turn LLM failure without replaying mutations."""
    if turn_state.get("placed_order") and turn_state.get("last_order"):
        o = turn_state["last_order"]
        save_planner_state(filters={}, context={})
        return {
            "kind": "ordered",
            "order": o,
            "text": f"Order {o['order_id']} placed for ₹{o['total']}. I’ll keep you updated.",
        }
    if turn_state.get("again_conf"):
        ag = turn_state["again_conf"]
        return {
            "kind": "again",
            "text": ag["message"],
            "confirmation_id": ag["confirmation_id"],
        }
    if turn_state.get("cancelled_order") and turn_state.get("last_order"):
        o = turn_state["last_order"]
        return {
            "kind": "status",
            "order": o,
            "text": f"Order {o['order_id']} · {o['status'].replace('_', ' ').title()}",
        }
    if turn_state.get("uncertain_mutation"):
        return refuse(
            "An action was in progress when the assistant timed out. Please check your cart and order status before retrying."
        )
    if turn_state.get("mutated_cart"):
        cart = await call_fn("view_cart")
        if not cart.get("items"):
            return {"kind": "cleared", "text": "Cart updated and is now empty."}
        if not cart.get("can_checkout", True):
            return refuse(
                "; ".join(cart.get("conflicts") or ["Cart has conflicts."])
                + " Please adjust or remove conflicting items before checkout."
            )
        if turn_state.get("last_preview"):
            return preview_reply(turn_state["last_preview"])
        return preview_reply(await call_fn("preview_order"))
    return None


async def _run_llm(
    message: str,
    key: str | None,
    session: ClientSession,
    call_fn,
    cfg: dict[str, Any],
    turn_state: dict[str, Any] | None = None,
    *,
    history: list[dict[str, Any]] | None = None,
    cart_summary: dict[str, Any] | None = None,
    recommendations: list[dict[str, Any]] | None = None,
    pending_action: dict[str, Any] | None = None,
    stage: str = "IDLE",
    intent_result: IntentResult | None = None,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Run an OpenAI-compatible tool-calling loop over the real MCP session.

    Enforces INTENT_TOOL_PERMISSIONS and hard place_order gates in code.
    """
    ts = turn_state if turn_state is not None else _new_turn_state()
    st = get_planner_state()
    p = st["profile"]
    active_c = OrderConstraints.from_filters_dict(st["filters"])
    pref = preference_summary()
    if intent_result is None:
        intent_result = route_intent(
            message,
            profile=p,
            cart_items=(cart_summary or {}).get("items"),
            recommendations=recommendations,
            pending_confirmation=bool(key),
            active_constraints=active_c,
            stage=stage,
            dish_index=DISH_INDEX,
            cuisines=ALL_CUISINES,
        )
    permitted_set = INTENT_TOOL_PERMISSIONS.get(intent_result.intent, frozenset())

    tools_resp = await session.list_tools()
    openai_tools = [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description or "",
                "parameters": t.inputSchema or {"type": "object", "properties": {}},
            },
        }
        for t in tools_resp.tools
        if (not permitted_set or t.name in permitted_set)
    ]
    allowed_tools = {t.name for t in tools_resp.tools}

    sys_prompt = build_system_prompt(
        profile=p,
        active_constraints=active_c.to_filters_dict(),
        cart_summary=cart_summary or {},
        recommendations=recommendations,
        pending_action=pending_action,
        stage=stage,
        order_count=pref["order_count"],
        allowed_tools=sorted(permitted_set),
        detected_intent=intent_result.intent.value,
    )

    messages: list[dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
    for hm in (history or [])[-int(cfg.get("history_turns", 8)) :]:
        if hm.get("role") in ("user", "assistant") and hm.get("content"):
            messages.append({"role": hm["role"], "content": str(hm["content"])[:600]})
    messages.append({"role": "user", "content": message})

    in_tokens = 0
    out_tokens = 0
    total_tool_calls = 0
    seen_reads: set[str] = set()
    max_rounds = int(cfg.get("max_tool_rounds", 6))
    max_calls = int(cfg.get("max_tool_calls", 10))
    timeout_s = float(cfg.get("timeout_s", 20.0))
    max_retries = int(cfg.get("max_retries", 2))
    temperature = float(cfg.get("temperature", 0.1))
    explicit_yes = _is_explicit_yes(message)

    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            for rnd in range(max_rounds):
                payload = None
                last_exc: Exception | None = None
                for attempt in range(max_retries + 1):
                    try:
                        resp = await client.post(
                            f"{cfg['base_url']}/chat/completions",
                            headers={
                                "Authorization": f"Bearer {cfg['api_key']}",
                                "Content-Type": "application/json",
                            },
                            json={
                                "model": cfg["model"],
                                "messages": messages,
                                "tools": openai_tools,
                                "tool_choice": "auto" if openai_tools else "none",
                                "temperature": temperature,
                            },
                        )
                        if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                            await asyncio.sleep(0.4 * (attempt + 1))
                            continue
                        resp.raise_for_status()
                        payload = resp.json()
                        break
                    except httpx.TimeoutException as te:
                        last_exc = te
                        break
                    except Exception as exc:
                        last_exc = exc
                        if attempt >= max_retries:
                            break
                        await asyncio.sleep(0.3 * (attempt + 1))
                if payload is None:
                    raise last_exc or RuntimeError("LLM provider returned no response")

                usage = payload.get("usage") or {}
                in_tokens += int(usage.get("prompt_tokens", 0) or 0)
                out_tokens += int(usage.get("completion_tokens", 0) or 0)

                choices = payload.get("choices") or []
                if not choices or not isinstance(choices[0], dict):
                    raise RuntimeError("Invalid LLM response structure")
                msg = choices[0].get("message") or {}
                tcalls = msg.get("tool_calls") or []
                if not tcalls:
                    text = (msg.get("content") or "").strip()
                    cost, cost_status = estimate_cost(cfg["model"], in_tokens, out_tokens)
                    meta = {
                        "mode": "hybrid-llm",
                        "provider": cfg["provider"],
                        "model": cfg["model"],
                        "tokens_in": in_tokens,
                        "tokens_out": out_tokens,
                        "tokens_total": in_tokens + out_tokens,
                        "cost_usd": cost,
                        "cost_status": cost_status,
                        "rounds": rnd + 1,
                        "tool_calls": total_tool_calls,
                    }
                    if ts["again_conf"]:
                        return {
                            "kind": "again",
                            "text": ts["again_conf"]["message"],
                            "confirmation_id": ts["again_conf"]["confirmation_id"],
                        }, meta
                    if ts["placed_order"] and ts["last_order"]:
                        o = ts["last_order"]
                        return {
                            "kind": "ordered",
                            "order": o,
                            "text": text or f"Order {o['order_id']} placed.",
                        }, meta
                    if ts["last_preview"]:
                        out = preview_reply(ts["last_preview"])
                        if text:
                            out["text"] = text
                        return out, meta
                    kind = "clarify" if "?" in text else "refuse"
                    return {"kind": kind, "text": text or "How can I help with your order?"}, meta

                messages.append(msg)
                for tc in tcalls:
                    if total_tool_calls >= max_calls:
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps({"error": "Tool call limit reached for this turn. Summarize current state."}),
                            }
                        )
                        continue
                    total_tool_calls += 1
                    fn_name = tc["function"]["name"]
                    if fn_name not in allowed_tools:
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps({"error": f"Unknown tool '{fn_name}'"}),
                            }
                        )
                        continue

                    # SHARED INTENT-TO-TOOL PERMISSION GATE
                    if not is_tool_allowed(intent_result.intent, fn_name):
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps({
                                    "error": f"BLOCKED BY INTENT POLICY: Tool '{fn_name}' is not allowed for intent '{intent_result.intent.value}'."
                                }),
                            }
                        )
                        continue

                    try:
                        fn_args = json.loads(tc["function"].get("arguments") or "{}")
                        if not isinstance(fn_args, dict):
                            raise ValueError("Arguments must be a JSON object")
                    except Exception:
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps({"error": "Invalid JSON tool arguments"}),
                            }
                        )
                        continue

                    if fn_name in ("search_restaurants", "get_menu", "view_cart", "track_order"):
                        sig = f"{fn_name}:{json.dumps(fn_args, sort_keys=True)}"
                        if sig in seen_reads:
                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc["id"],
                                    "content": json.dumps({"note": "Already queried with identical arguments in this turn."}),
                                }
                            )
                            continue
                        seen_reads.add(sig)

                    # HARD SAFETY GATE IN CODE:
                    if fn_name == "cancel_order":
                        tool_out = {"error": "Cancellation must use verified order routing."}
                    elif fn_name == "place_order":
                        if (
                            not explicit_yes
                            or not key
                            or ts["placed_order"]
                            or ts["mutated_cart"]
                            or ts["previewed"]
                        ):
                            tool_out = {
                                "error": "BLOCKED BY CODE GUARDRAIL: User has not explicitly confirmed this preview in a separate turn."
                            }
                        else:
                            fn_args["confirmation_id"] = key
                            ts["uncertain_mutation"] = True
                            try:
                                tool_out = await call_fn(fn_name, **fn_args)
                                ts["uncertain_mutation"] = False
                                if tool_out.get("requires_second_confirmation"):
                                    ts["again_conf"] = tool_out
                                elif tool_out.get("order"):
                                    ts["placed_order"] = True
                                    ts["last_order"] = tool_out["order"]
                            except ValueError as e:
                                ts["uncertain_mutation"] = False
                                tool_out = {"error": str(e)}
                    else:
                        is_mut = fn_name in ("add_to_cart", "cancel_order")
                        if is_mut:
                            ts["uncertain_mutation"] = True
                        try:
                            tool_out = await call_fn(fn_name, **fn_args)
                            if is_mut:
                                ts["uncertain_mutation"] = False
                            if fn_name == "add_to_cart":
                                ts["mutated_cart"] = True
                            elif fn_name == "preview_order":
                                ts["previewed"] = True
                                ts["last_preview"] = tool_out
                            elif fn_name == "cancel_order":
                                ts["cancelled_order"] = True
                                ts["last_order"] = tool_out
                        except ValueError as e:
                            if is_mut:
                                ts["uncertain_mutation"] = False
                            tool_out = {"error": str(e)}
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(tool_out),
                        }
                    )
    except Exception as exc:
        logger.warning("LLM mode failed (%s), reconciling safely", type(exc).__name__)
        return None
    return None


def _stage_for_reply(kind: str, *, cart_has_items: bool = False, has_recs: bool = False, order_status: str | None = None) -> str:
    if kind == "preview":
        return "AWAITING_CONFIRMATION"
    if kind == "again":
        return "AWAITING_SECOND_CONFIRMATION"
    if kind == "ordered":
        return "ORDER_PLACED"
    if kind == "status":
        if order_status == "CANCELLED":
            return "ORDER_CANCELLED"
        if order_status == "DELIVERED":
            return "ORDER_DELIVERED"
        return "ORDER_TRACKING"
    if kind == "cleared":
        return "IDLE"
    if has_recs:
        return "AWAITING_SELECTION"
    if cart_has_items:
        return "CART_ACTIVE"
    if kind == "clarify":
        return "BROWSING"
    return "IDLE"


async def stream(
    message: str,
    key: str | None,
    auth: str,
    *,
    conversation_id: str | None = None,
    client_request_id: str | None = None,
):
    """Stream SSE events (tool, delta, result) with persistent conversation memory over /mcp."""
    from commerce import uid as uid_var

    current_user_id = uid_var.get()
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def run():
        t_turn = time.perf_counter()
        conv_id: str | None = None
        try:
            conv = get_or_create_active_conversation(current_user_id, conversation_id)
            conv_id = conv["id"]

            if client_request_id:
                prev_exec = find_execution_by_client_request(current_user_id, client_request_id)
                if prev_exec is not None:
                    dup_reply = {
                        "kind": "clarify",
                        "text": "This request was already processed. Please check your cart or order status before retrying.",
                        "conversation_id": conv_id,
                        "duplicate_request": True,
                        "meta": {"mode": "idempotent-skip", "cost_usd": 0.0, "cost_status": "no_provider_calls"},
                    }
                    await queue.put({"delta": dup_reply["text"] + " "})
                    await queue.put({"result": dup_reply})
                    return

            append_message(current_user_id, conv_id, "user", message, message_type="text")
            history = get_messages(
                current_user_id,
                conv_id,
                recent_turns=max(2, get_settings().genie_history_turns),
            )

            prev_assistant = next((m["content"] for m in reversed(history[:-1]) if m.get("role") == "assistant"), None)
            prev_user = next((m["content"] for m in reversed(history[:-1]) if m.get("role") == "user"), None)

            url = os.getenv("MCP_URL") or get_settings().mcp_url
            async with httpx.AsyncClient(
                headers={"Authorization": auth}, trust_env=False, timeout=25
            ) as client, streamable_http_client(url, http_client=client) as (
                read,
                write,
                _,
            ), ClientSession(read, write) as session:
                await session.initialize()

                trace = []
                async def call(name: str, **args: Any):
                    clean_args = _sanitize_args(args)
                    t0 = time.perf_counter()
                    op_type = "mutation" if name in ("add_to_cart", "place_order", "cancel_order") else "read"
                    result = await session.call_tool(name, args)
                    dur_ms = round((time.perf_counter() - t0) * 1000, 1)
                    trace.append({"tool": name, "status": "error" if result.isError else "ok", "duration_ms": dur_ms})
                    if result.isError:
                        err_msg = result.content[0].text if result.content else "Tool error"
                        record_execution(
                            user_id=current_user_id,
                            conversation_id=conv_id,
                            client_request_id=client_request_id,
                            tool_name=name,
                            operation_type=op_type,
                            execution_status="error",
                            args=clean_args,
                            summary=err_msg[:180],
                            duration_ms=dur_ms,
                        )
                        await queue.put(
                            {
                                "tool": name,
                                "args": clean_args,
                                "status": "error",
                                "duration_ms": dur_ms,
                                "summary": err_msg[:120],
                            }
                        )
                        raise ValueError(err_msg)
                    data = result.structuredContent
                    summary = _summarize_tool_result(name, data or {})
                    record_execution(
                        user_id=current_user_id,
                        conversation_id=conv_id,
                        client_request_id=client_request_id,
                        tool_name=name,
                        operation_type=op_type,
                        execution_status="ok",
                        args=clean_args,
                        summary=summary,
                        duration_ms=dur_ms,
                    )
                    await queue.put(
                        {
                            "tool": name,
                            "args": clean_args,
                            "status": "ok",
                            "duration_ms": dur_ms,
                            "summary": summary,
                        }
                    )
                    return data

                st_init = get_planner_state()
                recent_orders = list_orders(limit=3)
                active_ord = recent_orders[0] if recent_orders else None
                intent_res = route_intent(
                    message,
                    profile=st_init["profile"],
                    recommendations=st_init["context"].get("suggestions"),
                    pending_confirmation=bool(key),
                    active_order=active_ord,
                    active_constraints=OrderConstraints.from_filters_dict(st_init["filters"]),
                    stage=conv["stage"],
                    prev_user_message=prev_user,
                    prev_assistant_message=prev_assistant,
                    dish_index=DISH_INDEX,
                    cuisines=ALL_CUISINES,
                )

                cfg = llm_config()
                reply: dict[str, Any] | None = None
                meta: dict[str, Any] = {
                    "mode": "deterministic",
                    "provider": "local",
                    "model": "planner-v3",
                    "tokens_in": 0,
                    "tokens_out": 0,
                    "tokens_total": 0,
                    "cost_usd": 0.0,
                    "cost_status": "no_provider_calls",
                    "fallback_used": False,
                }
                turn_state = _new_turn_state()
                # Only the immediately preceding assistant message in this owned conversation
                # may authorize a cancellation follow-up. Never infer its target from the latest order.
                previous = history[-2] if len(history) >= 2 and history[-2]["role"] == "assistant" else {}
                pending = previous.get("structured_metadata", {}).get("cancel_target")
                answer = message.strip(" .!?").casefold()
                if pending and answer in {"yes", "yes please", "yes cancel it", "confirm", "haan", "haan ji", "cancel it",
                                           "no", "no thanks", "nope", "nahi", "stop", "don't cancel", "do not cancel"}:
                    if answer in {"no", "no thanks", "nope", "nahi", "stop", "don't cancel", "do not cancel"}:
                        reply = ask("No cancellation made. Your order is unchanged.")
                    elif key or time.time() - previous["created_at"] > 120:
                        reply = ask("Please request cancellation again to verify the current order.")
                    else:
                        try:
                            reply = await _confirm_cancellation(pending, call)
                        except ValueError as exc:
                            reply = refuse(str(exc)[:220])
                use_planner = reply is not None or intent_res.intent in _DETERMINISTIC_SAFE_INTENTS

                if cfg and not use_planner:
                    cart_snap = {}
                    try:
                        cart_snap = await call("view_cart")
                    except Exception:
                        pass
                    st_now = get_planner_state()
                    ctx_now = st_now["context"]
                    llm_res = await _run_llm(
                        message,
                        key,
                        session,
                        call,
                        cfg,
                        turn_state,
                        history=history[:-1],
                        cart_summary=cart_snap,
                        recommendations=ctx_now.get("suggestions"),
                        pending_action=ctx_now.get("pending_action"),
                        stage=conv["stage"],
                        intent_result=intent_res,
                    )
                    if llm_res is not None:
                        reply, meta = llm_res
                    else:
                        reconciled = await reconcile_after_llm_failure(call, turn_state)
                        if reconciled is not None:
                            reply = reconciled
                            meta["mode"] = "reconciled"
                            meta["fallback_used"] = True
                        elif cfg.get("agent_mode") == "llm":
                            reply = refuse("Configured LLM provider is currently unavailable. No action was repeated.")
                            meta["mode"] = "llm-error"
                            meta["fallback_used"] = False
                        else:
                            meta["fallback_used"] = True

                if reply is None:
                    try:
                        reply = await plan(message, key, call, intent_result=intent_res)
                    except ValueError as e:
                        reply = refuse(str(e).split(": ")[-1][:220])

                st_after = get_planner_state()
                cart_after = reply.get("cart") if isinstance(reply.get("cart"), dict) else None
                order_after = reply.get("order") if isinstance(reply.get("order"), dict) else None
                order_status = order_after.get("status") if order_after else None
                stage = _stage_for_reply(
                    reply.get("kind", ""),
                    cart_has_items=bool((cart_after or {}).get("items")),
                    has_recs=bool(reply.get("recommendations")),
                    order_status=order_status,
                )
                reply["conversation_id"] = conv_id
                reply["stage"] = stage
                reply["intent"] = intent_res.intent.value
                reply["meta"] = meta

                msg_type = (
                    "cart_preview" if reply.get("kind") == "preview"
                    else "confirmation_request" if reply.get("kind") == "again"
                    else "order_result" if reply.get("kind") == "ordered"
                    else "recommendations" if reply.get("recommendations")
                    else "clarification" if reply.get("kind") == "clarify"
                    else "error" if reply.get("kind") == "refuse"
                    else "text"
                )
                append_message(
                    current_user_id,
                    conv_id,
                    "assistant",
                    reply["text"],
                    message_type=msg_type,
                    metadata={
                        "kind": reply.get("kind"),
                        "cancel_target": reply.get("cancel_target"),
                        "tool_trace": trace,
                        "stage": stage,
                        "intent": intent_res.intent.value,
                        "recommendations": reply.get("recommendations"),
                        "meta": meta,
                    },
                )
                snapshot = build_state_snapshot(
                    conversation_id=conv_id,
                    stage=stage,
                    profile=st_after["profile"],
                    filters=st_after["filters"],
                    recommendations=st_after["context"].get("suggestions"),
                    selected_dish_id=st_after["context"].get("selected_dish_id"),
                    cart_summary=cart_after,
                    pending_confirmation=bool(reply.get("confirmation_id")),
                    active_order_id=(order_after or {}).get("order_id") or st_after["context"].get("active_order_id"),
                    last_completed_order_id=st_after["context"].get("last_completed_order_id"),
                    last_intent=intent_res.intent.value,
                    pending_action=st_after["context"].get("pending_action"),
                    rejected_dish_ids=st_after["context"].get("rejected_dish_ids"),
                )
                save_conversation_state(
                    current_user_id,
                    conv_id,
                    stage=stage,
                    active_context=snapshot,
                    pending_action=st_after["context"].get("pending_action"),
                    pending_clarification=reply["text"] if reply.get("kind") == "clarify" else None,
                    title=message[:60] if conv["title"] == "New conversation" else None,
                )
                record_execution(
                    user_id=current_user_id,
                    conversation_id=conv_id,
                    client_request_id=client_request_id,
                    tool_name=None,
                    operation_type="llm_turn" if meta.get("mode") == "hybrid-llm" else "fallback",
                    execution_status="reconciled" if meta.get("mode") == "reconciled" else "ok",
                    args={"intent": intent_res.intent.value},
                    summary=f"{reply.get('kind')} ({meta.get('mode')})",
                    duration_ms=round((time.perf_counter() - t_turn) * 1000, 1),
                )

                for w in reply["text"].split(" "):
                    await queue.put({"delta": w + " "})
                    await asyncio.sleep(0.01)
                await queue.put({"result": reply})
        except ValueError as ve:
            await queue.put({"result": {**refuse(str(ve)[:220]), "conversation_id": conv_id}})
        except Exception:
            logging.exception("MCP client error")
            await queue.put(
                {
                    "result": {
                        **refuse("Could not verify the result. Check cart and order status before retrying."),
                        "conversation_id": conv_id,
                    }
                }
            )
        finally:
            await queue.put(None)

    task = asyncio.create_task(run())
    try:
        while (event := await queue.get()) is not None:
            yield "data: " + json.dumps(event) + "\n\n"
    finally:
        if not task.done():
            task.cancel()
