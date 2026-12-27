"""Centralized typed intent classification, routing, entity extraction & tool permissions.

Supports all 24 canonical intents using Pydantic models and strict intent-to-tool allowlists
shared across both Gemini tool-calling and deterministic fallback execution paths.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

from constraints import (
    OrderConstraints,
    classify_confirmation,
    detect_requested_city,
    extract_turn_constraints,
    normalize_text,
)
from genie.dishes import DishIndex, base_dish_name, extract_variant


class IntentType(str, Enum):
    GREETING = "GREETING"
    SEARCH_FOOD = "SEARCH_FOOD"
    RECOMMEND_FOOD = "RECOMMEND_FOOD"
    REFINE_SEARCH = "REFINE_SEARCH"
    CHANGE_BUDGET = "CHANGE_BUDGET"
    CHANGE_LOCATION = "CHANGE_LOCATION"
    SELECT_RECOMMENDATION = "SELECT_RECOMMENDATION"
    ADD_TO_CART = "ADD_TO_CART"
    REMOVE_FROM_CART = "REMOVE_FROM_CART"
    UPDATE_QUANTITY = "UPDATE_QUANTITY"
    REPLACE_ITEM = "REPLACE_ITEM"
    VIEW_CART = "VIEW_CART"
    CLEAR_CART = "CLEAR_CART"
    PREVIEW_ORDER = "PREVIEW_ORDER"
    CONFIRM_ORDER = "CONFIRM_ORDER"
    DECLINE_ORDER = "DECLINE_ORDER"
    TRACK_ORDER = "TRACK_ORDER"
    CANCEL_ORDER = "CANCEL_ORDER"
    VIEW_ORDER_HISTORY = "VIEW_ORDER_HISTORY"
    REORDER = "REORDER"
    UPDATE_PREFERENCES = "UPDATE_PREFERENCES"
    ALLERGY_UPDATE = "ALLERGY_UPDATE"
    ASK_CLARIFICATION = "ASK_CLARIFICATION"
    UNKNOWN = "UNKNOWN"


# Shared intent-to-MCP-tool permission matrix (enforced in BOTH Gemini and deterministic paths).
INTENT_TOOL_PERMISSIONS: dict[IntentType, frozenset[str]] = {
    IntentType.GREETING: frozenset(),
    IntentType.SEARCH_FOOD: frozenset({"search_restaurants", "get_menu"}),
    IntentType.RECOMMEND_FOOD: frozenset({"search_restaurants", "get_menu"}),
    IntentType.REFINE_SEARCH: frozenset({"search_restaurants", "get_menu"}),
    IntentType.CHANGE_BUDGET: frozenset({"view_cart", "search_restaurants"}),
    IntentType.CHANGE_LOCATION: frozenset(),
    IntentType.SELECT_RECOMMENDATION: frozenset({"view_cart", "add_to_cart", "preview_order"}),
    IntentType.ADD_TO_CART: frozenset({"view_cart", "search_restaurants", "get_menu", "add_to_cart", "preview_order"}),
    IntentType.REMOVE_FROM_CART: frozenset({"view_cart", "add_to_cart", "preview_order"}),
    IntentType.UPDATE_QUANTITY: frozenset({"view_cart", "add_to_cart", "preview_order"}),
    IntentType.REPLACE_ITEM: frozenset({"view_cart", "search_restaurants", "get_menu", "add_to_cart", "preview_order"}),
    IntentType.VIEW_CART: frozenset({"view_cart", "track_order"}),
    IntentType.CLEAR_CART: frozenset({"view_cart", "add_to_cart"}),
    IntentType.PREVIEW_ORDER: frozenset({"view_cart", "preview_order"}),
    IntentType.CONFIRM_ORDER: frozenset({"place_order"}),
    IntentType.DECLINE_ORDER: frozenset({"view_cart"}),
    IntentType.TRACK_ORDER: frozenset({"track_order"}),
    IntentType.CANCEL_ORDER: frozenset({"track_order", "cancel_order"}),
    IntentType.VIEW_ORDER_HISTORY: frozenset({"track_order"}),
    IntentType.REORDER: frozenset({"view_cart", "track_order", "add_to_cart", "preview_order"}),
    IntentType.UPDATE_PREFERENCES: frozenset({"view_cart", "search_restaurants"}),
    IntentType.ALLERGY_UPDATE: frozenset({"view_cart", "search_restaurants"}),
    IntentType.ASK_CLARIFICATION: frozenset(),
    IntentType.UNKNOWN: frozenset(),
}


def is_tool_allowed(intent: IntentType, tool_name: str) -> bool:
    """Return True iff `tool_name` is permitted under `intent`."""
    return tool_name in INTENT_TOOL_PERMISSIONS.get(intent, frozenset())


class IntentEntities(BaseModel):
    dish: str | None = None
    dish_query: str | None = None
    variant: str | None = None
    quantity: int | None = None
    quantity_op: str | None = None  # set | add | sub | mul
    budget: int | None = None
    raw_budget: int | None = None
    budget_inclusive: bool = True
    max_eta: int | None = None
    spice: str | None = None
    cuisine: str | None = None
    city: str | None = None
    city_supported: bool = True
    allergens: list[str] = Field(default_factory=list)
    diet: str | None = None
    order_id: str | None = None
    order_index: int | None = None
    reference_index: int | None = None
    reference_mode: str | None = None  # ordinal | last | cheapest | fastest | highest_rated
    restaurant_query: str | None = None
    replacement_query: str | None = None


class IntentResult(BaseModel):
    intent: IntentType
    confidence: float = Field(ge=0.0, le=1.0)
    entities: IntentEntities = Field(default_factory=IntentEntities)
    requires_clarification: bool = False
    requires_confirmation: bool = False
    is_negative_cancel: bool = False
    is_cancel_question: bool = False
    is_fuzzy_intent: bool = False
    is_fresh_search: bool = False
    is_alternative_request: bool = False
    remainder_text: str = ""
    reasoning: str = ""

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent.value,
            "confidence": round(self.confidence, 2),
            "entities": {
                "dish": self.entities.dish,
                "quantity": self.entities.quantity,
                "budget": self.entities.raw_budget if self.entities.raw_budget is not None else self.entities.budget,
                "city": self.entities.city,
                "allergens": self.entities.allergens,
                "order_id": self.entities.order_id,
            },
            "requires_clarification": self.requires_clarification,
            "requires_confirmation": self.requires_confirmation,
        }


# Backward-compatible legacy model used by tests/test_intent_and_references.py
IntentName = Literal[
    "GREETING",
    "SEARCH_FOOD",
    "SEARCH_RESTAURANT",
    "GET_MENU",
    "RECOMMEND_FOOD",
    "ADD_ITEM",
    "ADD_MULTIPLE_ITEMS",
    "SET_QUANTITY",
    "INCREASE_QUANTITY",
    "DECREASE_QUANTITY",
    "REMOVE_ITEM",
    "REPLACE_ITEM",
    "CLEAR_CART",
    "VIEW_CART",
    "PREVIEW_ORDER",
    "CONFIRM_ORDER",
    "DECLINE_ORDER",
    "TRACK_ORDER",
    "CANCEL_ORDER",
    "REORDER",
    "GET_USUAL",
    "MODIFY_CONSTRAINTS",
    "SELECT_RECOMMENDATION",
    "ANSWER_CLARIFICATION",
    "COMPARE_OPTIONS",
    "EXPLAIN_RECOMMENDATION",
    "UNKNOWN",
]


class AgentIntent(BaseModel):
    intent: IntentName = "UNKNOWN"
    dish_query: str | None = None
    restaurant_query: str | None = None
    cuisine: str | None = None
    quantity: int | None = None
    quantity_operation: str | None = None
    target_reference: str | None = None
    replacement_query: str | None = None
    requested_constraints: OrderConstraints = Field(default_factory=OrderConstraints)
    missing_information: list[str] = Field(default_factory=list)


_ORDINAL_PATTERNS: list[tuple[str, int]] = [
    (r"\b(?:first|1st|pehla|pehle|option 1|number 1|#1)\b", 0),
    (r"\b(?:second|2nd|doosra|dusra|option 2|number 2|#2)\b", 1),
    (r"\b(?:third|3rd|teesra|tisra|option 3|number 3|#3)\b", 2),
]

import difflib
import unicodedata

_ORDER_ID_RE = re.compile(r"(?:\border\s*(?:id\s*)?#?\s*|#)\s*([a-z0-9]{5,24})\b", re.IGNORECASE)
_CANCEL_VARIANTS = {
    "cancel", "canceled", "cancelled", "canceling", "cancelling",
    "cancle", "cancell", "cancl", "cncl", "cncel", "canel", "canzl",
    "cansel", "kancel", "cancelit", "cancleorder", "cancelorder",
}
_MERGEABLE_KEYWORDS = {
    "cancel", "cancelled", "canceled", "cancle", "cancell",
    "order", "delivery", "please", "status", "track", "stop", "checkout",
}
_FALSE_POSITIVE_CANCEL_WORDS = {
    "cannot", "cant", "center", "centre", "change", "charge", "check", "cheese",
    "chicken", "chilli", "choice", "choose", "chaat", "chana", "coffee", "combo",
    "confirm", "continue", "cook", "could", "create", "current", "curry", "custom",
    "cuisine", "candle", "channel", "cancer", "canteen", "campus", "camera", "cancel",
}
_NEGATIVE_CANCEL_RE = re.compile(
    r"\b(?:don'?t|do\s+not|never|please\s+don'?t|not\s+want\s+to|don'?t\s+want\s+to|dont\s+want\s+to|"
    r"no\s+longer\s+want\s+to|didn'?t\s+mean\s+to|mat)\s+(?:cancel|stop)\b"
    r"|\bi\s+(?:don'?t|do\s+not|dont)\s+want\s+(?:to\s+)?cancel\b"
    r"|\bkeep\s+(?:my|the|this)\s+order\b"
    r"|\b(?:cancel|stop)\s+mat\s+(?:karo|karna|kar\s+do)\b"
    r"|\bno\s+cancel\b|\bnahi\s+cancel\b"
)
_CANCEL_STATUS_QUESTION_RE = re.compile(
    r"\b(?:why|when|how|who)\s+(?:was|is|got|did)\s+(?:my|the|this)\s+order\s+(?:cancell?ed|cancel)\b"
    r"|\b(?:was|is|has)\s+(?:my|the|this)\s+order\s+(?:been\s+)?(?:cancell?ed|cancel)\b"
    r"|\bdid\s+(?:my|the)\s+order\s+get\s+(?:cancell?ed|cancel)\b"
)
_CANCEL_QUESTION_RE = re.compile(
    r"\b(?:can\s+i|is\s+it\s+possible\s+to|am\s+i\s+able\s+to|could\s+i|will\s+i\s+be\s+able\s+to|"
    r"may\s+i|would\s+i\s+be\s+able\s+to|how\s+to|how\s+do\s+i|possible\s+to)\s+cancel\b"
    r"|\b(?:is|are)\s+(?:my\s+|the\s+)?order\s+cancell?able\b"
    r"|\bcancell?ation\s+(?:allowed|possible|window|policy|available)\b"
    r"|\bwhat\s+if\s+i\s+cancel\b"
)
_CANCEL_TARGET_WORDS = {
    "order", "orders", "delivery", "food", "meal", "it", "this", "that",
    "current", "active", "latest", "last", "previous", "second", "first",
    "third", "1st", "2nd", "3rd", "my", "please", "plz", "pls", "want",
    "need", "would", "karo", "kardo", "kar", "now", "asap", "immediately",
}
_CANCEL_ORDER_RE = re.compile(
    r"\b(?:cancel|stop)\s+(?:my|the|this|that|latest|last|previous|current|active)?\s*(?:[a-z0-9\s\-]{0,35})?\s*(?:order|delivery|food|meal)\b"
    r"|\b(?:cancel|stop)\s+(?:order|it|this|that)\b"
    r"|\bplease\s+(?:cancel|stop)(?:\s+(?:it|this|that))?\b"
    r"|\bi\s+(?:want|need|would\s+like)\s+to\s+(?:cancel|stop)\b"
    r"|\b(?:cancel|stop)\s+(?:my|the)\s+(?!cart\b|checkout\b)[a-z][a-z\s\-]{1,30}$"
    r"|\bi\s+don'?t\s+want\s+(?:this|my|the)\s+(?:order|food|delivery)(?:\s+anymore)?\b"
    r"|\bcancel\s+the\s+([a-z][a-z\s\-]{1,30})\s+i\s+ordered\b"
    r"|\bcancel\s+(?:the\s+)?(?:first|second|third|1st|2nd|3rd|previous|last|latest)\b"
)


def _collapse_repeats(tok: str) -> str:
    """Collapse 3+ consecutive identical letters ('cancellll' -> 'cancel'); never touch digits ('1000')."""
    if len(tok) <= 2 or tok.isdigit():
        return tok
    return re.sub(r"([a-z])\1{2,}", r"\1", tok)


def _edit_dist_small(a: str, b: str) -> int:
    if abs(len(a) - len(b)) > 2:
        return 3
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = curr
    return prev[-1]


def _is_fuzzy_cancel_token(tok: str) -> tuple[bool, bool]:
    """Return (is_cancel_like, is_fuzzy). Never classifies 'cannot'/'chicken'/'change' as cancel."""
    t = _collapse_repeats(tok.lower())
    if t in ("cancelled", "canceled"):
        return True, False
    if t in ("cancel", "canceling", "cancelling"):
        return True, False
    if t in _CANCEL_VARIANTS:
        return True, True
    if len(t) < 4 or len(t) > 11 or t in _FALSE_POSITIVE_CANCEL_WORDS:
        return False, False
    if t.startswith("ca") and "n" in t and ("l" in t or t.endswith("e")):
        ed = _edit_dist_small(t, "cancel")
        sim = difflib.SequenceMatcher(None, t, "cancel").ratio()
        if ed <= 2 and sim >= 0.78:
            return True, True
    return False, False


def normalize_user_text(text: str) -> tuple[str, bool]:
    """Normalize typos, accidental spaces, punctuation, repeated chars & cancel/order splits.

    Returns (normalized_text, used_fuzzy_cancel).
    """
    if not text:
        return "", False
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    # Preserve apostrophes inside don't / didn't / can't
    s = re.sub(r"[^a-z0-9#'\s]+", " ", s)
    raw_toks = [_collapse_repeats(tok) for tok in s.split()]
    if not raw_toks:
        return "", False

    # Step 1: Repair accidental space splits (e.g. 'can cel' -> 'cancel', 'or der' -> 'order', 'c an cel' -> 'cancel')
    merged: list[str] = []
    i = 0
    used_fuzzy = False
    while i < len(raw_toks):
        merged_hit = False
        for span in (3, 2):
            if i + span <= len(raw_toks):
                parts = raw_toks[i : i + span]
                # Never merge real words like "can i" or "do not" or digits
                if any(p.isdigit() for p in parts):
                    continue
                joined = "".join(parts)
                if joined in _MERGEABLE_KEYWORDS or joined in _CANCEL_VARIANTS:
                    if joined in _CANCEL_VARIANTS and joined != "cancel":
                        merged.append("cancel")
                        used_fuzzy = True
                    elif joined == "cancel":
                        merged.append("cancel")
                        used_fuzzy = True  # space-split repair
                    else:
                        merged.append(joined)
                    i += span
                    merged_hit = True
                    break
        if not merged_hit:
            tok = raw_toks[i]
            # Handle common SMS/typing abbreviations
            if tok in ("plz", "pls"):
                tok = "please"
            is_c, is_f = _is_fuzzy_cancel_token(tok)
            if is_c:
                merged.append("cancel")
                if is_f:
                    used_fuzzy = True
            else:
                merged.append(tok)
            i += 1

    return " ".join(merged), used_fuzzy


def _extract_order_ordinal(t: str) -> int | None:
    """Extract 0-based order index from phrases like 'cancel the second order' (newest-first)."""
    if re.search(r"\b(?:second|2nd|previous)\s+(?:order|delivery)\b|\b(?:cancel|stop)\s+(?:the\s+)?(?:second|2nd)\b", t):
        return 1
    if re.search(r"\b(?:third|3rd)\s+(?:order|delivery)\b|\b(?:cancel|stop)\s+(?:the\s+)?(?:third|3rd)\b", t):
        return 2
    if re.search(r"\b(?:fourth|4th)\s+(?:order|delivery)\b", t):
        return 3
    if re.search(r"\b(?:fifth|5th)\s+(?:order|delivery)\b", t):
        return 4
    if re.search(r"\b(?:first|1st|latest|last|current|active|most\s+recent)\s+(?:order|delivery)\b|\b(?:cancel|stop)\s+(?:the\s+)?(?:first|1st|latest|last)\b", t):
        return 0
    return None
_CHECKOUT_PREVIEW_RE = re.compile(
    r"^(?:please\s+)?(?:preview|checkout|check\s+out|order\s+now|order\s+this|order\s+it|"
    r"proceed\s+(?:with\s+)?(?:my\s+|the\s+|this\s+)?order|proceed\s+to\s+checkout|"
    r"place\s+(?:this|the|my|it)?\s*(?:order|food)?|confirm\s+(?:my|the|this)\s+(?:food|order|cart)|"
    r"book\s+it|go\s+ahead\s+with\s+(?:this|it|my\s+order|the\s+order)|"
    r"buy\s+(?:this|it|now)|finalize\s+(?:my\s+|the\s+)?order|complete\s+(?:my\s+|the\s+)?order)\b"
    r"|\bplace\s+(?:my\s+|the\s+)?([a-z][a-z0-9\s\-]{1,35}?)\s+order\b"
    r"|\bproceed\s+with\s+(?:my\s+|the\s+)?([a-z][a-z0-9\s\-]{1,35}?)\s+order\b"
    r"|\bcheckout\s+(?:my\s+|the\s+)?([a-z][a-z0-9\s\-]{1,35})\b"
)
_CART_READ_RE = re.compile(
    r"^(?:please\s+)?(?:(?:show|view|display|check|list|tell)(?:\s+me)?\s+(?:my\s+|the\s+)?(?:cart|basket|bag|total|bill)"
    r"|what(?:'s|\s+is)\s+(?:in\s+)?(?:my\s+|the\s+)?(?:cart|basket|bag|total|bill))\b"
    r"|\bshow\s+my\s+cart\b|\bview\s+my\s+cart\b"
)
_ORDER_HISTORY_RE = re.compile(
    r"\b(?:order\s+history|past\s+orders|previous\s+orders|my\s+orders|show\s+(?:my\s+)?orders|list\s+(?:my\s+)?orders)\b"
)
_TRACK_ORDER_RE = re.compile(
    r"\b(?:track|status|where\s+is\s+my\s+order|where's\s+my\s+order|my\s+order\s+status|order\s+status|"
    r"delivery\s+status|tell\s+me\s+(?:my\s+)?order\s+status|how\s+long\s+for\s+my\s+order)\b"
)
_GREETING_RE = re.compile(r"^(?:hi|hello|hey|namaste|good\s+(?:morning|afternoon|evening)|help|what\s+can\s+you\s+do)$")
_CHANGE_BUDGET_RE = re.compile(
    r"\b(?:change|set|update|raise|lower|increase|reduce|make)\s+(?:my\s+|the\s+)?budget\b"
    r"|\bnew\s+budget\b|\bactually[, ]+(?:change|set|make)\s+(?:my\s+|the\s+)?budget\b"
)
_CLEAR_CART_RE = re.compile(r"\b(?:clear\s+(?:my\s+)?cart|empty\s+(?:my\s+)?cart|remove\s+all|start\s+over)\b")
_ALTERNATIVE_RE = re.compile(r"\b(?:something\s+else|something\s+different|other\s+options|show\s+others|another\s+option|different\s+dish|no,?\s+something\s+different)\b")
_CHEAPER_RE = re.compile(r"\b(?:something\s+cheaper|cheaper\s+options?|lower\s+price|make\s+it\s+cheaper|cheaper\s+alternatives?|less\s+expensive)\b")
_FASTER_RE = re.compile(r"\b(?:something\s+faster|faster\s+options?|quicker|sooner|faster\s+delivery)\b")
_NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "ek": 1, "do": 2, "teen": 3, "chaar": 4,
    "char": 4, "paanch": 5, "panch": 5, "das": 10,
}


def resolve_reference(
    text: str,
    recommendations: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    """Resolve positional or comparative references against previously displayed recommendations."""
    if not recommendations:
        return None
    t = normalize_text(text)
    for pat, idx in _ORDINAL_PATTERNS:
        if re.search(pat, t) and idx < len(recommendations):
            return recommendations[idx]
    if re.search(r"\b(?:last one|last option|aakhri|akhri)\b", t):
        return recommendations[-1]
    if re.search(r"\b(?:cheapest|cheaper one|sasta wala|lowest price)\b", t):
        return min(
            recommendations,
            key=lambda x: (
                int(x.get("price", 10**7)),
                int(x.get("eta_minutes", 10**7)),
                -float(x.get("rating", 0.0)),
                str(x.get("id", "")),
            ),
        )
    if re.search(r"\b(?:fastest|quicker|jaldi wala|lowest eta)\b", t):
        return min(
            recommendations,
            key=lambda x: (
                int(x.get("eta_minutes", 10**7)),
                int(x.get("price", 10**7)),
                -float(x.get("rating", 0.0)),
                str(x.get("id", "")),
            ),
        )
    if re.search(r"\b(?:highest rated|higher rated|best rated|top rated)\b", t):
        return max(
            recommendations,
            key=lambda x: (float(x.get("rating", 0)), -int(x.get("price", 0))),
        )
    return None


def _detect_reference_meta(t: str) -> tuple[int | None, str | None]:
    for pat, idx in _ORDINAL_PATTERNS:
        if re.search(pat, t):
            return idx, "ordinal"
    if re.search(r"\b(?:last one|last option|aakhri|akhri)\b", t):
        return -1, "last"
    if re.search(r"\b(?:cheapest|cheaper one|sasta wala|lowest price)\b", t):
        return None, "cheapest"
    if re.search(r"\b(?:fastest|quicker|jaldi wala|lowest eta)\b", t):
        return None, "fastest"
    if re.search(r"\b(?:highest rated|higher rated|best rated|top rated)\b", t):
        return None, "highest_rated"
    return None, None


def _extract_order_id(text: str) -> str | None:
    # Avoid matching "#1", "#2", "order status", "order placed", "order history", etc.
    for m in _ORDER_ID_RE.finditer(text):
        cand = m.group(1).strip()
        if cand.lower() in ("status", "history", "placed", "again", "please", "cancel", "total", "food", "this", "that", "items", "item"):
            continue
        if (any(ch.isdigit() for ch in cand) or re.fullmatch(r"[a-fA-F]{8,20}", cand)) and len(cand) >= 4:
            return cand
    return None


def extract_quantity(t: str) -> int | None:
    m = re.search(
        r"\b(?:for |make it |set to |order |add |give me |get me |want |^)(\d+|one|two|three|four|five|six|seven|eight|nine|ten|ek|do|teen|chaar|char|paanch|panch|das)\b(?!\s*(?:min|rupee|rs|inr|budget|limit|cap|max|baje|star|rating))",
        t,
    )
    if not m:
        return None
    raw = m.group(1)
    return int(raw) if raw.isdigit() else _NUM_WORDS.get(raw)


def normalize_hinglish_turn(text: str) -> str:
    """Translate common Hinglish ordering commands & cancel typos into normalized English equivalents."""
    # Normalize monetary prefixes before ASCII cleanup can erase currency or thousands separators.
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = re.sub(r"(?:₹|\b(?:inr|rs\.?)\s*)?\s*\b(\d+)\s*(?:rupees?\s+)?(budget|limit|cap|max)\b",
                  lambda m: " budget " + m[1] + " ", text, flags=re.I)
    text = re.sub(r"₹\s*(?=\d)", "rs ", text)
    pre_norm, _ = normalize_user_text(text)
    t = normalize_text(pre_norm or text)
    t = re.sub(r"\b(?:nhi|nahin)\b", "nahi", t)
    t = re.sub(r"\b(?:chahie|chaiye)\b", "chahiye", t)
    t = re.sub(r"\bsirf\s+veg\b", "veg", t)
    t = re.sub(r"\bnonveg\s+nahi(?:\s+chahiye)?\b", "veg", t)
    t = re.sub(r"\begg\s+chalega\b", "eggetarian", t)
    t = re.sub(r"\bbahut\s+spicy\b", "very spicy", t)
    t = re.sub(r"\bthoda\s+teekha\b", "spicy", t)
    t = re.sub(r"\b(?:bilkul\s+spicy\s+nahi|kam\s+masala)\b", "mild", t)
    t = re.sub(r"\bpehle\s+wale\s+se\s+kam\s+spicy\b", "less spicy", t)
    t = re.sub(r"\baadhe\s+ghante\s+ke\s+andar\b", "within 30 minutes", t)
    t = re.sub(r"\b(\d+)\s*minutes?\s*(?:mein|me|ke\s+andar|se\s+kam)\b", r"within \1 minutes", t)
    t = re.sub(r"\border\s+kaha\s+tak\s+aaya\b", "track my order", t)
    t = re.sub(r"\bpehle\s+wala\s+repeat\s+karo\b", "repeat last order", t)
    t = re.sub(r"\bmera\s+usual\b", "my usual", t)
    # Hinglish order cancellation (preserve negative 'cancel mat karo' / 'nahi cancel karo'!)
    if not re.search(r"\bcancel\s+mat\b|\bmat\s+cancel\b|\bnahi\s+cancel\b", t):
        t = re.sub(r"\bmera\s+order\s+cancel\s+(?:karo|kar\s+do|kardo|krdo|kro)\b", "cancel my order", t)
        t = re.sub(r"\b(.+?)\s+order\s+cancel\s+(?:karo|kar\s+do|kardo|krdo|kro)\b", r"cancel \1 order", t)
        t = re.sub(r"\bcancel\s+(?:karo|kar\s+do|kardo|krdo|kro)\b", "cancel order", t)
    # Combined multi-allergen Hinglish
    t = re.sub(
        r"\b(peanuts?|groundnuts?|dairy|milk|lactose|gluten|wheat|soy[a]?|eggs?|shellfish)\s+aur\s+(peanuts?|groundnuts?|dairy|milk|lactose|gluten|wheat|soy[a]?|eggs?|shellfish)\s+(?:dono\s+)?(?:nahi|mat)(?:\s+chahiye|\s+add\s+karna|\s+dena)?\b",
        r"without \1 and \2",
        t,
    )
    t = re.sub(
        r"\b(peanuts?|groundnuts?|dairy|milk|lactose|gluten|wheat|soy[a]?|eggs?|shellfish|nuts?)\s+(?:se\s+allergy(?:\s+hai)?|mat\s+(?:add\s+karna|daalna|dalna|dena))\b",
        r"without \1",
        t,
    )
    t = re.sub(r"\bdono\s+mila\s*ke\s*(?:rs\.?|₹)?\s*([\d,]+)\s*(?:ke\s+andar|se\s+kam)\b", r"under \1", t)
    t = re.sub(r"\bdono\s+mila\s*ke\s*(?:rs\.?|₹)?\s*([\d,]+)\s*tak\b", r"up to \1", t)
    t = re.sub(r"(?:rs\.?|₹)?\s*([\d,]+)\s*(?:ke\s*andar|se\s*kam)\b", r"under \1", t)
    t = re.sub(r"\bbudget\s*(?:rs\.?|₹)?\s*([\d,]+)\s*(?:tak|hai)\b", r"up to \1", t)
    t = re.sub(r"(?:rs\.?|₹)?\s*([\d,]+)\s*tak\b", r"up to \1", t)
    t = re.sub(
        r"\b(peanuts?|groundnuts?|dairy|milk|lactose|gluten|wheat|soy[a]?|eggs?|shellfish|nuts?|tree[ _-]?nuts?)\s+nahi(?:\s+chahiye)?\b",
        r"without \1",
        t,
    )
    t = re.sub(r"\b(?:isko|is ko|ise)\s+double\s+kar\s+do\b", "double it", t)
    t = re.sub(r"\b(?:isko|is ko|ise)\s+(ek|do|teen|chaar|char|paanch|panch|\d+)\s+kar\s+do\b", r"make it \1", t)
    t = re.sub(r"\bek\s+aur\s+(?:add\s+karo|dal\s+do|daal\s+do|de\s+do|chahiye)\b", "add one more", t)
    t = re.sub(r"\bthoda\s+kam\s+spicy\b", "less spicy", t)
    t = re.sub(r"\bsame\s+order\s+repeat\s+karo\b", "repeat last order", t)
    t = re.sub(r"\bmujhe\s+", "", t)
    t = re.sub(r"\bchahiye\b", "", t)
    t = re.sub(r"\bdikhao\b", "show", t)
    m_swap = re.search(r"(.+?)\s+ki\s+jagah\s+(.+?)(?:\s+kar\s+do)?$", t)
    if m_swap:
        t = f"swap {m_swap.group(1).strip()} for {m_swap.group(2).strip()}"
    t = re.sub(r"\border\s+kar\s+do\b", "confirm", t)
    t = re.sub(r"^(.+?)\s+order\s+karo$", r"order \1", t)
    t = re.sub(r"\bnahi\s+cancel\s+karo\b", "no", t)
    t = re.sub(r"\b(?:ruko|mat\s+karo)\b", "no", t)
    t = re.sub(r"\bjaldi\s+delivery\b", "within 25 minutes", t)
    t = re.sub(r"\b(pehla|pehle|dusra|doosra|teesra|tisra)\s+wala\b", r"\1", t)
    return " ".join(t.split())


def route_intent(
    text: str,
    *,
    profile: dict[str, Any] | None = None,
    cart_items: list[dict[str, Any]] | None = None,
    recommendations: list[dict[str, Any]] | None = None,
    pending_confirmation: bool = False,
    active_order: dict[str, Any] | None = None,
    active_constraints: OrderConstraints | None = None,
    stage: str = "IDLE",
    prev_user_message: str | None = None,
    prev_assistant_message: str | None = None,
    dish_index: DishIndex | None = None,
    cuisines: set[str] | None = None,
) -> IntentResult:
    """Context-aware typed intent router covering all 24 intents with priority rules."""
    # Restore normalized cancel/order tokens on Hinglish output
    raw = text or ""
    pre_norm, used_fuzzy_cancel = normalize_user_text(raw)
    t = normalize_hinglish_turn(raw)
    cart = cart_items or []
    recs = recommendations or []
    has_cart = bool(cart)
    has_recs = bool(recs)
    has_active_order = bool(active_order) and str(active_order.get("status", "")) not in ("CANCELLED", "DELIVERED")
    is_awaiting_confirm = bool(pending_confirmation) or stage in ("AWAITING_CONFIRMATION", "AWAITING_SECOND_CONFIRMATION", "AWAITING_ORDER_CONFIRMATION")

    # Extract baseline entities
    extracted_c, c_meta = extract_turn_constraints(t, cuisines=cuisines)
    city, city_supported = detect_requested_city(raw)
    order_id = _extract_order_id(raw)
    order_index = _extract_order_ordinal(t)
    qty = extract_quantity(t)
    ref_idx, ref_mode = _detect_reference_meta(t)
    variant = extract_variant(raw)

    dish_name: str | None = None
    dish_query: str | None = None
    if dish_index is not None:
        order_items = (active_order or {}).get("items") if active_order else None
        dres = dish_index.resolve(
            raw,
            cart_items=cart,
            order_items=order_items,
            recommendations=recs,
            allow_fuzzy=True,
            fuzzy_threshold=0.85,
        )
        if dres.status == "exact" and dres.base_name:
            dish_name = dres.base_name
            dish_query = dres.matched_query
        elif dres.status == "ambiguous" and dres.matched_query:
            dish_name = dres.matched_query
            dish_query = dres.matched_query
        elif dres.matched_query:
            dish_query = dres.matched_query

    spice_label = None
    if extracted_c.min_spice is not None and extracted_c.min_spice >= 5:
        spice_label = "very_spicy"
    elif extracted_c.min_spice is not None and extracted_c.min_spice >= 4:
        spice_label = "spicy"
    elif extracted_c.max_spice is not None and extracted_c.max_spice <= 2:
        spice_label = "mild"
    elif extracted_c.min_spice == 3 and extracted_c.max_spice == 3:
        spice_label = "medium"

    entities = IntentEntities(
        dish=dish_name,
        dish_query=dish_query,
        variant=variant,
        quantity=qty,
        budget=extracted_c.max_total,
        raw_budget=extracted_c.raw_total_limit,
        budget_inclusive=extracted_c.total_inclusive,
        max_eta=extracted_c.max_eta_minutes,
        spice=spice_label,
        cuisine=extracted_c.cuisine,
        city=city,
        city_supported=city_supported,
        allergens=list(extracted_c.excluded_allergens),
        diet=extracted_c.diet,
        order_id=order_id,
        order_index=order_index,
        reference_index=ref_idx,
        reference_mode=ref_mode,
    )

    # ── PRIORITY 1: Negation & Safety Checks (BEFORE any cancellation or confirmation!) ──
    if _NEGATIVE_CANCEL_RE.search(t) or _NEGATIVE_CANCEL_RE.search(pre_norm):
        return IntentResult(
            intent=IntentType.CANCEL_ORDER,
            confidence=0.98,
            entities=entities,
            is_negative_cancel=True,
            reasoning="Negative cancellation instruction detected — must not cancel.",
        )

    # Status enquiry about a cancelled order ("why was my order cancelled?") -> TRACK_ORDER, never cancel!
    if _CANCEL_STATUS_QUESTION_RE.search(t) or _CANCEL_STATUS_QUESTION_RE.search(pre_norm):
        return IntentResult(
            intent=IntentType.TRACK_ORDER,
            confidence=0.96,
            entities=entities,
            reasoning="Status enquiry about order cancellation — read-only tracking.",
        )

    # Cancellation eligibility question ("can I cancel my order?", "is my order cancellable?")
    if _CANCEL_QUESTION_RE.search(t) or _CANCEL_QUESTION_RE.search(pre_norm):
        return IntentResult(
            intent=IntentType.CANCEL_ORDER,
            confidence=0.96,
            entities=entities,
            is_cancel_question=True,
            reasoning="Cancellation eligibility question — inspect status without cancelling.",
        )

    # ── PRIORITY 2: Clear Order Cancellation vs Pending Checkout Decline ──
    is_bare_cancel = t in ("cancel", "cancel checkout", "cancel it", "cancel this", "cancel that", "stop", "please cancel")
    has_explicit_order_target = bool(
        re.search(r"\b(?:order|delivery|food|meal)\b", t)
        or order_id is not None
        or order_index is not None
        or (dish_name and active_order and any(dish_name.lower() in it.get("name", "").lower() for it in active_order.get("items", [])))
    )

    # Pending checkout decline takes priority over order cancellation when awaiting confirmation
    # and user says bare "cancel" / "cancel it" / "cancel this" / "cancel checkout" (no order ID/word!)
    if is_awaiting_confirm and is_bare_cancel and not has_explicit_order_target:
        return IntentResult(
            intent=IntentType.DECLINE_ORDER,
            confidence=0.97,
            entities=entities,
            reasoning="User declined pending unplaced checkout confirmation.",
        )

    # Check clear cancellation phrases (including typo/space-split repaired 'cancel')
    if (
        _CANCEL_ORDER_RE.search(t)
        or (t == "cancel" and (has_active_order or not is_awaiting_confirm))
        or (is_bare_cancel and (has_active_order or active_order is not None))
        or (
            "cancel" in t.split()
            and not re.search(r"\bcancel\s+(?:my\s+|the\s+)?cart\b", t)
            and (
                has_explicit_order_target
                or bool(set(t.split()) & _CANCEL_TARGET_WORDS)
                or has_active_order
            )
        )
    ) and not re.search(r"\bcancel\s+(?:my\s+|the\s+)?cart\b", t):
        # Safety invariant: if match relied solely on a fuzzy typo with NO contextual/target clue, ask for clarification!
        has_clear_clue = bool(has_explicit_order_target or len(t.split()) >= 2 or has_active_order)
        if used_fuzzy_cancel and not has_clear_clue:
            return IntentResult(
                intent=IntentType.ASK_CLARIFICATION,
                confidence=0.55,
                entities=entities,
                requires_clarification=True,
                is_fuzzy_intent=True,
                reasoning="Fuzzy cancellation keyword without clear target or active order — ask for clarification.",
            )
        return IntentResult(
            intent=IntentType.CANCEL_ORDER,
            confidence=0.90 if used_fuzzy_cancel else 0.96,
            entities=entities,
            is_fuzzy_intent=used_fuzzy_cancel,
            reasoning="Order cancellation request matched" + (" (normalized typo/split)." if used_fuzzy_cancel else "."),
        )

    # ── PRIORITY 3: Explicit confirmations / declines / conditional yes ──
    conf = classify_confirmation(raw)
    if conf.kind == "explicit_yes":
        return IntentResult(
            intent=IntentType.CONFIRM_ORDER,
            confidence=0.99,
            entities=entities,
            requires_confirmation=False,
            reasoning="Explicit confirmation word matched.",
        )
    if conf.kind == "explicit_no":
        return IntentResult(
            intent=IntentType.DECLINE_ORDER,
            confidence=0.98,
            entities=entities,
            reasoning="Explicit refusal word matched.",
        )
    if conf.kind == "conditional_yes":
        sub = route_intent(
            conf.remainder_text,
            profile=profile,
            cart_items=cart,
            recommendations=recs,
            pending_confirmation=False,
            active_order=active_order,
            active_constraints=active_constraints,
            stage=stage,
            dish_index=dish_index,
            cuisines=cuisines,
        )
        sub.remainder_text = conf.remainder_text
        sub.requires_confirmation = True
        sub.reasoning = f"Conditional approval routed remainder as {sub.intent.value}."
        return sub

    # 5. Clear cart (explicit)
    if _CLEAR_CART_RE.search(t):
        return IntentResult(
            intent=IntentType.CLEAR_CART,
            confidence=0.98,
            entities=entities,
            reasoning="Clear cart request matched.",
        )

    # 6. Order history vs tracking
    if _ORDER_HISTORY_RE.search(t) and not _TRACK_ORDER_RE.search(t):
        return IntentResult(
            intent=IntentType.VIEW_ORDER_HISTORY,
            confidence=0.94,
            entities=entities,
            reasoning="Order history request matched.",
        )
    if _TRACK_ORDER_RE.search(t):
        return IntentResult(
            intent=IntentType.TRACK_ORDER,
            confidence=0.96,
            entities=entities,
            reasoning="Order tracking/status request matched.",
        )

    # 7. View cart (read-only)
    if _CART_READ_RE.search(t) or t in ("cart", "my cart", "whats in my cart", "what's in my cart", "basket", "total"):
        return IntentResult(
            intent=IntentType.VIEW_CART,
            confidence=0.98,
            entities=entities,
            reasoning="Cart read request matched.",
        )

    # 8. Greeting / help
    if _GREETING_RE.match(t):
        return IntentResult(
            intent=IntentType.GREETING,
            confidence=0.98,
            entities=entities,
            reasoning="Greeting or help query.",
        )

    # 9. Reorder / usual
    if re.search(r"\b(?:my usual|usual|reorder|order my usual|repeat last order|same as last time)\b", t):
        return IntentResult(
            intent=IntentType.REORDER,
            confidence=0.95,
            entities=entities,
            requires_confirmation=True,
            reasoning="Reorder / usual meal request.",
        )

    # 10. Checkout / Preview order ("place panipuri order", "order this", "proceed with my order", "checkout", "book it")
    # Priority OVER generic search/add!
    m_chk = _CHECKOUT_PREVIEW_RE.search(t)
    # Exclude explicit new quantity/dish requests like "order 2 chicken biryanis" or "order paneer"
    is_new_qty_order = bool(re.match(r"^order\s+(?!this\b|it\b|now\b|that\b)(\d+|one|two|three|four|five|six|seven|eight|nine|ten|[a-z])", t))
    if m_chk and not is_new_qty_order and not re.search(r"\b(?:under|below|within|without|avoid|allergic|spicy|mild|suggest|recommend|show)\b", t):
        return IntentResult(
            intent=IntentType.PREVIEW_ORDER,
            confidence=0.96,
            entities=entities,
            requires_confirmation=True,
            reasoning="Checkout/preview request matched; forbidden to search or add items.",
        )

    # 11. Explicit location mismatch or unsupported city check (BEFORE committing search constraints!)
    user_city = (profile or {}).get("city")
    if city is not None and (not city_supported or (user_city and city != user_city)):
        return IntentResult(
            intent=IntentType.CHANGE_LOCATION,
            confidence=0.95,
            entities=entities,
            requires_clarification=True,
            reasoning=f"Requested city '{city}' is {'unsupported' if not city_supported else f'different from profile city {user_city}'}.",
        )

    # 12. Cart edits: remove, replace/swap, update quantity
    if t.startswith("remove") or re.search(r"\bremove\s+(?:the\s+)?[a-z]+\s+from\s+(?:my\s+)?cart\b", t):
        return IntentResult(
            intent=IntentType.REMOVE_FROM_CART,
            confidence=0.95,
            entities=entities,
            reasoning="Remove item from cart.",
        )
    if re.search(r"\b(?:one more|add another|add one more|plus one)\b", t):
        entities.quantity = 1
        entities.quantity_op = "add"
        return IntentResult(
            intent=IntentType.UPDATE_QUANTITY,
            confidence=0.95,
            entities=entities,
            requires_confirmation=True,
            reasoning="Increment cart item quantity.",
        )
    if re.match(r"^(?:reduce|decrease|one less|remove one portion)\b", t):
        entities.quantity = qty or 1
        entities.quantity_op = "sub"
        return IntentResult(
            intent=IntentType.UPDATE_QUANTITY,
            confidence=0.94,
            entities=entities,
            requires_confirmation=True,
            reasoning="Decrement cart item quantity.",
        )
    if re.match(r"^(?:make it|set to|double it)\b", t):
        entities.quantity_op = "mul" if "double" in t else "set"
        return IntentResult(
            intent=IntentType.UPDATE_QUANTITY,
            confidence=0.94,
            entities=entities,
            requires_confirmation=True,
            reasoning="Update cart item quantity.",
        )
    if re.match(r"^(?:swap|replace|change)\b", t) and not _CHANGE_BUDGET_RE.search(t) and not re.search(r"\b(?:city|location)\b", t):
        return IntentResult(
            intent=IntentType.REPLACE_ITEM,
            confidence=0.93,
            entities=entities,
            requires_confirmation=True,
            reasoning="Replace cart item.",
        )
    if re.search(r"\bless spicy\b", t) and has_cart:
        return IntentResult(
            intent=IntentType.REPLACE_ITEM,
            confidence=0.90,
            entities=entities,
            requires_confirmation=True,
            reasoning="Replace cart item with less spicy alternative.",
        )

    # 13. Selection from recommendations (ordinal / cheapest / fastest / highest rated)
    if (ref_mode is not None) and not re.search(r"\b(?:suggest|recommend|show|find|list|change\s+(?:my\s+)?budget)\b", t):
        if has_recs or re.search(r"\b(?:first one|second one|third one|cheapest|fastest)\b", t):
            return IntentResult(
                intent=IntentType.SELECT_RECOMMENDATION,
                confidence=0.94,
                entities=entities,
                requires_confirmation=True,
                requires_clarification=not has_recs,
                reasoning="Reference to a previously displayed recommendation.",
            )

    # 14. Explicit budget change ("change my budget to ₹250 and suggest something else")
    if _CHANGE_BUDGET_RE.search(t):
        return IntentResult(
            intent=IntentType.CHANGE_BUDGET,
            confidence=0.95,
            entities=entities,
            is_alternative_request=bool(_ALTERNATIVE_RE.search(t)),
            reasoning="Explicit budget update request.",
        )

    # 15. Alternative / refinement ("something else", "something cheaper", "something faster")
    if _ALTERNATIVE_RE.search(t) or _CHEAPER_RE.search(t) or _FASTER_RE.search(t):
        return IntentResult(
            intent=IntentType.REFINE_SEARCH,
            confidence=0.92,
            entities=entities,
            is_alternative_request=bool(_ALTERNATIVE_RE.search(t)),
            reasoning="Refining previous search results.",
        )

    # 16. Browse / recommend food
    if re.search(r"\b(?:suggest|recommendations?|suggestions?|what should i eat|weather|right now|rainy|hot outside)\b", t):
        return IntentResult(
            intent=IntentType.RECOMMEND_FOOD,
            confidence=0.92,
            entities=entities,
            is_fresh_search=True,
            reasoning="Food recommendation request.",
        )
    if re.match(r"^(?:please\s+)?(?:show|list|find)\b", t) and not re.search(r"\b(?:cart|order|status)\b", t):
        return IntentResult(
            intent=IntentType.SEARCH_FOOD,
            confidence=0.92,
            entities=entities,
            is_fresh_search=True,
            reasoning="Explicit food search request.",
        )
    if re.match(r"^i\s+(?:want|need|would\s+like)\s+(?:a\s+|some\s+)?(?:vegetarian\s+|veg\s+|jain\s+|spicy\s+|mild\s+|light\s+)*(?:food|meal|options|dinner|lunch|breakfast|snack)\b", t):
        return IntentResult(
            intent=IntentType.SEARCH_FOOD,
            confidence=0.92,
            entities=entities,
            is_fresh_search=True,
            reasoning="Fresh food search request with constraints.",
        )

    # 17. Allergy / dietary update only (no dish, cuisine, meal word, budget, ETA, or spice requested)
    has_allergen_or_diet = bool(extracted_c.excluded_allergens or extracted_c.unsupported_exclusions or c_meta.get("attempted_allergen_relaxation"))
    has_meal_word = bool(re.search(r"\b(?:order|food|meal|options|dinner|lunch|breakfast|snack|sweet|dessert|dosa|biryani|paneer|chicken|dal|rice|curry|noodles|paratha|idli|samosa|roll|salad|brownie|puri|bhaji|vada|chaat)\b", t))
    has_order_constraint = bool(
        extracted_c.max_total is not None
        or extracted_c.max_eta_minutes is not None
        or extracted_c.min_spice is not None
        or extracted_c.max_spice is not None
    )
    if has_allergen_or_diet and not dish_name and not extracted_c.cuisine and not has_meal_word and not has_order_constraint:
        return IntentResult(
            intent=IntentType.ALLERGY_UPDATE,
            confidence=0.90,
            entities=entities,
            reasoning="Allergy/exclusion update without a specific dish.",
        )

    # 18. Explicit add/order dish OR direct dish name ("pani puri", "order paneer", "order chicken biryani", "spicy paneer under 500")
    if dish_name or re.search(r"\bfrom\s+.+", t) or extracted_c.cuisine:
        # Check if user explicitly asks to browse options with constraints vs add a dish
        if re.search(r"\b(?:options?|ideas?)\b", t):
            return IntentResult(
                intent=IntentType.SEARCH_FOOD,
                confidence=0.88,
                entities=entities,
                is_fresh_search=True,
            )
        return IntentResult(
            intent=IntentType.ADD_TO_CART,
            confidence=0.90 if dish_name else 0.80,
            entities=entities,
            requires_confirmation=True,
            is_fresh_search=not has_cart,
            reasoning="Specific dish/cuisine add request.",
        )

    # 19. Pure constraint refinement with existing cart or search
    if c_meta.get("has_new_constraint") and (has_cart or has_recs):
        return IntentResult(
            intent=IntentType.REFINE_SEARCH if not has_cart else IntentType.UPDATE_PREFERENCES,
            confidence=0.85,
            entities=entities,
            reasoning="Constraint-only follow-up against existing cart or search.",
        )

    # 20. Open-ended meal intent with constraints (e.g. "spicy under 300", "something light", "order 10 ... recommend")
    if extracted_c.max_total is not None or extracted_c.max_eta_minutes is not None or re.search(
        r"\b(?:spicy|mild|jain|dinner|lunch|breakfast|vegetarian|veg|surprise|light|nonveg|snack|sweet|dessert|recommend)\b", t
    ):
        return IntentResult(
            intent=IntentType.ADD_TO_CART if not re.search(r"\b(?:options?|choices?)\b", t) else IntentType.SEARCH_FOOD,
            confidence=0.78,
            entities=entities,
            is_fresh_search=True,
            reasoning="Constraint-driven meal request.",
        )

    # 21. Reply answering a pending clarification
    if stage in ("AWAITING_CLARIFICATION", "COLLECTING_REQUIREMENTS") and prev_assistant_message and "?" in prev_assistant_message:
        return IntentResult(
            intent=IntentType.ASK_CLARIFICATION,
            confidence=0.65,
            entities=entities,
            requires_clarification=True,
            reasoning="Follow-up to prior clarification question.",
        )

    # 22. Unknown intent — strictly read-only / clarification only, NEVER mutates cart!
    return IntentResult(
        intent=IntentType.UNKNOWN,
        confidence=0.25,
        entities=entities,
        requires_clarification=True,
        reasoning="Could not confidently map message to an actionable intent.",
    )


def classify_intent(text: str, *, has_cart: bool = False, has_recs: bool = False) -> AgentIntent:
    """Backward-compatible lightweight intent classifier preserved for legacy callers/tests."""
    conf = classify_confirmation(text)
    if conf.kind == "explicit_yes":
        return AgentIntent(intent="CONFIRM_ORDER")
    if conf.kind == "explicit_no":
        return AgentIntent(intent="DECLINE_ORDER")
    if conf.kind == "conditional_yes":
        return AgentIntent(intent="MODIFY_CONSTRAINTS", target_reference=conf.remainder_text)

    t = normalize_hinglish_turn(text)
    if t in ("hi", "hello", "hey", "namaste", "help", "what can you do"):
        return AgentIntent(intent="GREETING")
    if re.search(r"\b(clear cart|empty cart|remove all|start over)\b", t):
        return AgentIntent(intent="CLEAR_CART")
    if _CANCEL_ORDER_RE.search(t) or _NEGATIVE_CANCEL_RE.search(t) or _CANCEL_QUESTION_RE.search(t):
        return AgentIntent(intent="CANCEL_ORDER")
    if _TRACK_ORDER_RE.search(t):
        return AgentIntent(intent="TRACK_ORDER")
    if re.search(r"\b(my usual|usual|reorder|repeat last order)\b", t):
        return AgentIntent(intent="GET_USUAL")
    if _CART_READ_RE.search(t) or t in ("cart", "view cart", "show cart"):
        return AgentIntent(intent="VIEW_CART")
    if t in ("preview", "checkout", "order now") or _CHECKOUT_PREVIEW_RE.search(t):
        return AgentIntent(intent="PREVIEW_ORDER")
    if has_recs and resolve_reference(t, [{"id": "1"}, {"id": "2"}, {"id": "3"}]) is not None:
        return AgentIntent(intent="SELECT_RECOMMENDATION")
    if re.search(r"\b(one more|add another|add one more|plus one)\b", t):
        return AgentIntent(intent="INCREASE_QUANTITY", quantity=1, quantity_operation="add")
    if re.search(r"\b(reduce|decrease|one less|remove one portion)\b", t):
        return AgentIntent(intent="DECREASE_QUANTITY", quantity=1, quantity_operation="sub")
    if t.startswith("remove"):
        return AgentIntent(intent="REMOVE_ITEM")
    if t.startswith(("swap", "replace", "change", "less spicy")):
        return AgentIntent(intent="REPLACE_ITEM")
    if t.startswith(("make it", "set to", "double it")):
        return AgentIntent(intent="SET_QUANTITY", quantity_operation="mul" if "double" in t else "set")
    if re.search(r"\b(what should i eat|suggest|recommend|weather|show me)\b", t):
        return AgentIntent(intent="RECOMMEND_FOOD")
    if re.search(r"\b(cheaper|faster|something else|lower price)\b", t):
        return AgentIntent(intent="SEARCH_FOOD")
    if has_cart and re.search(r"\b(under|below|within|without|no |avoid)\b", t):
        return AgentIntent(intent="MODIFY_CONSTRAINTS")
    return AgentIntent(intent="SEARCH_FOOD")
