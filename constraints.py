"""Structured order constraints, deterministic extraction, confirmation classification, and merging.

Enforces safety invariants in code across Genie (LLM + deterministic), REST, and MCP:
- Saved profile dietary & allergen restrictions are the immutable floor and can never be weakened.
- Omitted fields in follow-up messages retain active conversational constraints.
- Explicit budget revisions ("actually make the budget ₹700") replace prior conversational limits.
- Conditional approvals ("yes, but make it two", "yes, without dairy") never auto-place an order.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

SUPPORTED_DIETS: set[str] = {"veg", "jain", "eggetarian", "nonveg"}
SUPPORTED_CITIES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "chennai": "Chennai",
    "madras": "Chennai",
    "hyderabad": "Hyderabad",
    "pune": "Pune",
}
_KNOWN_UNSUPPORTED_CITIES: dict[str, str] = {
    "kolkata": "Kolkata",
    "calcutta": "Kolkata",
    "jaipur": "Jaipur",
    "ahmedabad": "Ahmedabad",
    "surat": "Surat",
    "lucknow": "Lucknow",
    "noida": "Noida",
    "gurgaon": "Gurgaon",
    "gurugram": "Gurugram",
    "kochi": "Kochi",
    "cochin": "Kochi",
    "indore": "Indore",
    "bhopal": "Bhopal",
    "nagpur": "Nagpur",
    "chandigarh": "Chandigarh",
    "coimbatore": "Coimbatore",
    "visakhapatnam": "Visakhapatnam",
    "vizag": "Visakhapatnam",
    "mysuru": "Mysuru",
    "mysore": "Mysuru",
    "patna": "Patna",
    "goa": "Goa",
    "london": "London",
    "new york": "New York",
    "dubai": "Dubai",
    "singapore": "Singapore",
}
_NON_CITY_IN_WORDS: set[str] = {
    "the", "my", "your", "our", "this", "that", "a", "an", "mind", "stock", "budget",
    "cart", "order", "queue", "progress", "transit", "advance", "fact", "general",
    "case", "time", "hindi", "english", "hinglish", "minutes", "minute", "min", "hrs",
    "hours", "hour", "rs", "inr", "rupees", "veg", "jain", "nonveg", "spicy", "mild",
    "detail", "total", "bengaluru", "delhi", "mumbai", "chennai", "hyderabad", "pune",
}


def detect_requested_city(text: str) -> tuple[str | None, bool]:
    """Detect whether the user references a delivery city.

    Returns (canonical_city_name, is_supported). Returns (None, True) when no city is mentioned.
    """
    t = " ".join(text.lower().strip(" .!?").split())
    # 1. Exact supported city aliases anywhere as whole words
    for alias in sorted(SUPPORTED_CITIES.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", t):
            return SUPPORTED_CITIES[alias], True
    # 2. Known unsupported cities anywhere as whole words
    for alias in sorted(_KNOWN_UNSUPPORTED_CITIES.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", t):
            return _KNOWN_UNSUPPORTED_CITIES[alias], False
    # 3. Explicit change/deliver-in pattern for any other city name
    m = re.search(
        r"\b(?:deliver(?:\s+it)?\s+(?:in|to)|change\s+(?:my\s+)?(?:city|location)\s+to|switch\s+(?:my\s+)?(?:city|location)\s+to|ship\s+to)\s+([a-z][a-z\s]{2,20}?)(?:\s+(?:please|under|within|with|without|for|budget|right|now)|[,.;!?]|$)",
        t,
    )
    if m:
        cand = m.group(1).strip()
        if cand and cand not in _NON_CITY_IN_WORDS and not re.search(r"\d", cand):
            return cand.title(), False
    return None, True


DIET_STRICTNESS: dict[str, int] = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}

SUPPORTED_ALLERGENS: set[str] = {
    "peanut",
    "tree_nut",
    "soy",
    "gluten",
    "dairy",
    "shellfish",
    "egg",
}

ALLERGEN_ALIAS_MAP: dict[str, str] = {
    "groundnut": "peanut",
    "milk": "dairy",
    "lactose": "dairy",
    "soya": "soy",
    "treenut": "tree_nut",
    "wheat": "gluten",
    "shrimp": "shellfish",
    "prawn": "shellfish",
    "cashew": "tree_nut",
    "almond": "tree_nut",
}

ALLERGEN_PATTERNS: list[tuple[str, str]] = [
    (r"peanuts?|groundnuts?", "peanut"),
    (r"tree[ _-]?nuts?|cashews?|almonds?", "tree_nut"),
    (r"dairy|milk|lactose", "dairy"),
    (r"gluten|wheat", "gluten"),
    (r"soy[a]?", "soy"),
    (r"eggs?", "egg"),
    (r"shellfish|prawns?|shrimp", "shellfish"),
    (r"nuts?", "nuts"),
]

HARMLESS_NO_FOLLOWERS = (
    r"problem|worries|worry|thanks|thank|hurry|rush|idea|issue|preference|limit|budget|"
    r"doubt|waiting|delay|meat|chicken|fish|seafood|nonveg|non-veg|spicy|spice|onion|garlic|"
    r"peanuts?|groundnuts?|tree[ _-]?nuts?|cashews?|almonds?|dairy|milk|gluten|wheat|soya?|"
    r"eggs?|shellfish|nuts?|prawns?|shrimp|more|order|longer|way"
)

EXACT_YES_WORDS: set[str] = {
    "yes",
    "yes please",
    "yes confirm",
    "confirm",
    "confirm order",
    "place it",
    "place order",
    "go ahead",
    "haan",
    "ha",
    "haan ji",
    "hanji",
    "ok confirm",
    "sure confirm",
}

EXACT_NO_WORDS: set[str] = {
    "no",
    "nope",
    "stop",
    "ruko",
    "nahi",
    "nhi",
    "nahin",
    "nah",
    "na",
    "cancel",
    "cancel checkout",
    "dont order",
    "don't order",
    "dont place",
    "don't place",
    "mat karo",
    "not now",
}

_CONDITIONAL_LEAD_RE = re.compile(
    r"^(?:yes|yeah|yup|yep|sure|ok|okay|haan|ha|hanji|haan ji|confirm|go ahead|place it)"
    r"\s*(?:[,;:\-–—]+|\b(?:but|however|except|and|also|if|only|actually|instead|"
    r"lekin|par|magar|make|set|double|add|remove|swap|replace|change|without|no|avoid|"
    r"under|below|within|up to|max|budget|less|more|mild|spicy|jain|veg|bina)\b)\s*(.+)$"
)

_NUM_MAP: dict[str, int] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "chaar": 4,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "das": 10,
}

_TEXT_REPLACEMENTS: list[tuple[str, str]] = [
    ("biryanis", "biryani"),
    ("dosas", "dosa"),
    ("parathas", "paratha"),
    ("idlis", "idli"),
    ("samosas", "samosa"),
    ("rolls", "roll"),
    ("salads", "salad"),
    ("brownies", "brownie"),
    ("non-veg", "nonveg"),
    ("non veg", "nonveg"),
    ("teekha", "spicy"),
    ("tikha", "spicy"),
    ("mirchi", "spicy"),
    ("meetha", "dessert"),
    ("mithai", "dessert"),
    ("halka", "light"),
    ("kam spicy", "mild"),
    ("bina", "without"),
    ("jaldi", "25 minutes"),
    ("sasta", "under 250"),
    ("cancel kar do", "cancel my order"),
    ("mera usual", "my usual"),
    ("three hundred", "300"),
    ("two hundred", "200"),
    ("four hundred", "400"),
    ("five hundred", "500"),
    ("six hundred", "600"),
    ("seven hundred", "700"),
    ("eight hundred", "800"),
    ("two thousand", "2000"),
    ("one thousand", "1000"),
]


def normalize_text(text: str) -> str:
    """Lowercase, strip punctuation edges, and normalize common plurals/Hinglish synonyms."""
    t = text.lower().strip(" .!?")
    for old, new in _TEXT_REPLACEMENTS:
        t = t.replace(old, new)
    return " ".join(t.split())


def normalize_allergens(xs: list[str] | tuple[str, ...] | set[str]) -> list[str]:
    """Normalize allergen labels & aliases, rejecting unsupported labels with a clear error."""
    out: set[str] = set()
    for raw in xs:
        x = raw.strip().lower().replace(" ", "_").replace("-", "_").removesuffix("s")
        if x == "nut":
            out.update(["peanut", "tree_nut"])
            continue
        x = ALLERGEN_ALIAS_MAP.get(x, x)
        if x not in SUPPORTED_ALLERGENS:
            raise ValueError(
                f"Unsupported allergen '{raw}'. Available labels: {', '.join(sorted(SUPPORTED_ALLERGENS))}."
            )
        out.add(x)
    return sorted(out)


def _expand_allergen_token(token: str) -> list[str]:
    t = token.strip().lower().replace("-", "_").replace(" ", "_")
    if t in ("nut", "nuts"):
        return ["peanut", "tree_nut"]
    t_s = t.removesuffix("s")
    if t_s in ("nut",):
        return ["peanut", "tree_nut"]
    mapped = ALLERGEN_ALIAS_MAP.get(t_s, ALLERGEN_ALIAS_MAP.get(t, t_s))
    return [mapped] if mapped in SUPPORTED_ALLERGENS else []


class OrderConstraints(BaseModel):
    """Typed active ordering constraints separated into hard safety rules and limits."""

    diet: str | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    max_total: int | None = None
    raw_total_limit: int | None = None
    total_inclusive: bool = True
    max_unit_price: int | None = None
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    min_restaurant_rating: float | None = None
    cuisine: str | None = None
    restaurant_id: str | None = None
    city: str | None = None
    unsupported_exclusions: list[str] = Field(default_factory=list)
    sources: dict[str, str] = Field(default_factory=dict)
    relaxed_fields: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    needs_clarification: str | None = None

    def has_active_filters(self) -> bool:
        return any(
            [
                self.diet is not None,
                bool(self.excluded_allergens),
                self.max_total is not None,
                self.max_unit_price is not None,
                self.max_eta_minutes is not None,
                self.min_spice is not None,
                self.max_spice is not None,
                self.min_restaurant_rating is not None,
                bool(self.cuisine),
                bool(self.restaurant_id),
                bool(self.unsupported_exclusions),
            ]
        )

    def to_filters_dict(self) -> dict[str, Any]:
        """Serialize into backward-compatible UserRow.filters_json format."""
        out: dict[str, Any] = {}
        if self.max_total is not None:
            out["cap"] = int(self.max_total)
        if self.raw_total_limit is not None:
            out["raw_total_limit"] = int(self.raw_total_limit)
        if not self.total_inclusive:
            out["total_inclusive"] = False
        if self.max_unit_price is not None:
            out["max_unit_price"] = int(self.max_unit_price)
        if self.max_eta_minutes is not None:
            out["max_eta"] = int(self.max_eta_minutes)
        if self.min_spice is not None:
            out["min_spice"] = int(self.min_spice)
        if self.max_spice is not None:
            out["max_spice"] = int(self.max_spice)
        if self.min_restaurant_rating is not None:
            out["min_rating"] = float(self.min_restaurant_rating)
        if self.diet:
            out["diet"] = self.diet
        if self.excluded_allergens:
            out["exclude_allergens"] = sorted(set(self.excluded_allergens))
        if self.restaurant_id:
            out["restaurant_id"] = self.restaurant_id
        if self.cuisine:
            out["cuisine"] = self.cuisine
        if self.city:
            out["city"] = self.city
        if self.unsupported_exclusions:
            out["unsupported_exclusions"] = sorted(set(self.unsupported_exclusions))
        if self.sources:
            out["sources"] = dict(self.sources)
        return out

    def to_search_kwargs(self) -> dict[str, Any]:
        """Build kwargs compatible with commerce.search_restaurants()."""
        out: dict[str, Any] = {}
        if self.max_eta_minutes is not None:
            out["max_eta"] = self.max_eta_minutes
        if self.min_spice is not None:
            out["min_spice"] = self.min_spice
        if self.max_spice is not None:
            out["max_spice"] = self.max_spice
        if self.min_restaurant_rating is not None:
            out["min_rating"] = self.min_restaurant_rating
        if self.diet:
            out["diet"] = self.diet
        if self.excluded_allergens:
            out["exclude_allergens"] = list(self.excluded_allergens)
        if self.restaurant_id:
            out["restaurant_id"] = self.restaurant_id
        if self.cuisine:
            out["cuisine"] = self.cuisine
        return out

    @classmethod
    def from_filters_dict(cls, data: dict[str, Any] | None) -> "OrderConstraints":
        if not data:
            return cls()
        raw_avoid = data.get("exclude_allergens") or []
        clean_avoid: list[str] = []
        for a in raw_avoid:
            clean_avoid.extend(_expand_allergen_token(str(a)))
        cap = data.get("cap")
        if cap is None:
            cap = data.get("max_total")
        return cls(
            diet=data.get("diet"),
            excluded_allergens=sorted(set(clean_avoid)),
            max_total=int(cap) if cap is not None else None,
            raw_total_limit=(
                int(data["raw_total_limit"])
                if data.get("raw_total_limit") is not None
                else (int(cap) if cap is not None else None)
            ),
            total_inclusive=bool(data.get("total_inclusive", True)),
            max_unit_price=(
                int(data["max_unit_price"])
                if data.get("max_unit_price") is not None
                else None
            ),
            max_eta_minutes=(
                int(data["max_eta"])
                if data.get("max_eta") is not None
                else (int(data["max_eta_minutes"]) if data.get("max_eta_minutes") is not None else None)
            ),
            min_spice=int(data["min_spice"]) if data.get("min_spice") is not None else None,
            max_spice=int(data["max_spice"]) if data.get("max_spice") is not None else None,
            min_restaurant_rating=(
                float(data["min_rating"])
                if data.get("min_rating") is not None
                else (float(data["min_restaurant_rating"]) if data.get("min_restaurant_rating") is not None else None)
            ),
            cuisine=data.get("cuisine"),
            restaurant_id=data.get("restaurant_id"),
            city=data.get("city"),
            unsupported_exclusions=sorted(set(data.get("unsupported_exclusions") or [])),
            sources=dict(data.get("sources") or {}),
        )


ConfirmationKind = Literal["explicit_yes", "conditional_yes", "explicit_no", "other"]


class IntentClassification(BaseModel):
    kind: ConfirmationKind
    remainder_text: str = ""


def classify_confirmation(text: str) -> IntentClassification:
    """Strictly separate pure explicit approval from conditional approval or refusal.

    Any message combining approval with a modification or new constraint (e.g. "yes, but make it two",
    "yes, without dairy", "haan, lekin do kar do") is classified as conditional_yes and MUST NEVER
    trigger place_order directly.
    """
    t = normalize_text(text)
    t_clean = re.sub(r"[,;]+", " ", t)
    t_clean = " ".join(t_clean.split())

    if t in EXACT_YES_WORDS or t_clean in EXACT_YES_WORDS:
        return IntentClassification(kind="explicit_yes")

    if t in EXACT_NO_WORDS or t_clean in EXACT_NO_WORDS:
        return IntentClassification(kind="explicit_no")

    m_cond = _CONDITIONAL_LEAD_RE.match(t)
    if m_cond:
        # Remove leading connector words so remainder flows naturally into edit/constraint parser.
        rem = m_cond.group(1).strip(" ,;:-")
        # Wait: keep leading keywords like "without", "no", "under", "make", "swap", "less"
        full_after_yes = re.sub(
            r"^(?:yes|yeah|yup|yep|sure|ok|okay|haan|ha|hanji|haan ji|confirm|go ahead|place it)"
            r"\s*(?:[,;:\-–—]+|\s)\s*(?:(?:but|however|and|also|lekin|par|magar|actually|instead)\s+)*",
            "",
            t,
        ).strip(" ,;:-")
        rem = full_after_yes or rem
        # Avoid treating "yes please order" or "yes confirm please" as conditional if nothing actionable follows
        if rem in ("please", "thanks", "thank you", "now", "order", "confirm", "confirm order"):
            if t.startswith(("yes", "haan", "ha", "hanji", "confirm", "go ahead", "place it")):
                return IntentClassification(kind="explicit_yes")
        # Handle Hinglish "do kar do" / "teen kar do" -> "make it 2" / "make it 3"
        m_hi = re.match(r"^(\d+|ek|do|teen|chaar|char|paanch|panch|das)\s*kar\s*do\b(.*)$", rem)
        if m_hi:
            num_raw = m_hi.group(1)
            n = int(num_raw) if num_raw.isdigit() else _NUM_MAP.get(num_raw, 1)
            rem = f"make it {n} {m_hi.group(2)}".strip()
        return IntentClassification(kind="conditional_yes", remainder_text=rem)

    return IntentClassification(kind="other")


def _extract_allergen_lists(t: str) -> tuple[list[str], list[str], bool]:
    """Return (supported_exclusions, unsupported_exclusions, attempted_relaxation)."""
    supported: set[str] = set()
    unsupported: list[str] = []
    attempted_relaxation = False

    # Detect explicit attempts to ignore/drop allergies ("ignore my peanut allergy", "allow peanuts", "include dairy")
    if re.search(
        r"\b(?:ignore|skip|drop|remove|override|disable|forget)\b.{0,24}\b(?:allerg|restriction|exclusion)",
        t,
    ) or re.search(
        r"\b(?:allow|include|add back|okay with|ok with|can eat|can have)\b\s+(?:peanuts?|groundnuts?|dairy|milk|gluten|wheat|soy[a]?|eggs?|shellfish|prawns?|shrimp|tree[ _-]?nuts?|cashews?|almonds?|nuts?)\b",
        t,
    ):
        attempted_relaxation = True

    # 1. Known allergen patterns directly preceded by negative keywords or followed by -free
    for pattern, label in ALLERGEN_PATTERNS:
        if re.search(
            r"(?:(?:no|without|avoid|allergic to|exclude|free of|skip)\s+(?:"
            + pattern
            + r")\b|\b(?:"
            + pattern
            + r")[- ]free\b)",
            t,
        ):
            if label == "nuts":
                supported.update(["peanut", "tree_nut"])
            else:
                supported.add(label)

    # 2. Compound lists: "no peanuts or dairy", "without milk, soy and eggs", "allergic to peanuts and shellfish"
    compound_re = re.compile(
        r"\b(?:allergic to|without|avoid|no|exclude|free of)\s+([^.;!?]+)"
    )
    known_stop_words = {
        "under", "below", "within", "up", "max", "budget", "less", "more", "in",
        "for", "from", "make", "set", "keep", "add", "swap", "replace", "change",
        "spicy", "mild", "light", "medium", "jain", "veg", "vegetarian", "nonveg",
        "eggetarian", "min", "minute", "minutes", "rs", "inr", "rupee", "rupees",
        "rating", "rated", "star", "stars", "please", "thanks", "thank", "and", "or",
        "also", "but", "however", "with", "me", "my", "it", "the", "a", "an",
        "something", "anything", "meal", "dish", "food", "order", "dosa", "biryani",
        "paneer", "chicken", "egg", "dal", "rice", "noodles", "curry", "paratha",
        "idli", "samosa", "roll", "salad", "brownie", "dessert", "desserts",
        "problem", "worries", "worry", "hurry", "rush", "idea", "issue",
        "preference", "limit", "doubt", "waiting", "delay", "meat", "fish",
        "seafood", "spice", "onion", "garlic", "longer", "way",
    }

    for m in compound_re.finditer(t):
        phrase = m.group(1)
        # Cut off at clause boundaries
        phrase = re.split(r"\b(?:under|below|within|up to|max|budget|in \d|from |make |set |keep |swap |replace |change |add |for \d)\b", phrase)[0]
        parts = re.split(r"\s*(?:,|/|\band\b|\bor\b|\bplus\b|\bnor\b)\s*", phrase)
        for idx, raw_part in enumerate(parts):
            part = raw_part.strip()
            if not part:
                continue
            # First token might be "tree nut" (two words)
            two = " ".join(part.split()[:2])
            if two in ("tree nut", "tree nuts"):
                supported.add("tree_nut")
                continue
            head = part.split()[0]
            if head in ("tree_nut", "tree_nuts"):
                supported.add("tree_nut")
                continue
            expanded = _expand_allergen_token(head)
            if expanded:
                supported.update(expanded)
                continue
            # Only treat as unsupported exclusion if it's the direct target of the negative phrase
            # (idx == 0) or preceded by a known allergen in the same compound list.
            if idx == 0 and head not in known_stop_words and not head.isdigit() and re.match(r"^[a-z][a-z_-]{1,}$", head):
                # Check if this is literally "without sesame" / "no msg" / "allergic to mustard"
                if re.search(rf"\b(?:allergic to|without|avoid|no)\s+(?!{HARMLESS_NO_FOLLOWERS}\b){re.escape(head)}\b", t):
                    unsupported.append(head)
            elif idx > 0 and supported and head not in known_stop_words and not head.isdigit() and re.match(r"^[a-z][a-z_-]{2,}$", head):
                # e.g., "no peanuts or sesame"
                unsupported.append(head)

    # 3. Handle explicit "onion" / "garlic" only if user did NOT say jain
    if re.search(r"\b(?:no|without|avoid)\s+(?:onion|garlic)\b", t) and "jain" not in t:
        if "onion/garlic" not in unsupported:
            unsupported.append("onion/garlic")

    # Deduplicate unsupported while excluding anything already recognized as supported
    clean_unsupported = []
    for u in unsupported:
        if not _expand_allergen_token(u) and u not in clean_unsupported:
            clean_unsupported.append(u)

    return sorted(supported), clean_unsupported, attempted_relaxation


def _extract_budgets(t: str) -> tuple[int | None, int | None, bool, int | None, bool, list[str]]:
    """Return (max_total, raw_total_limit, total_inclusive, max_unit_price, revised, contradictions)."""
    contradictions: list[str] = []
    max_unit_price: int | None = None

    # Durations, ratings, order IDs, and standalone quantities never represent monetary budgets.
    t = re.sub(r"\b\d+\s*(?:min(?:ute)?s?|hours?|hrs?)\b", "duration", t)
    t = re.sub(r"\b(?:order\s*)?#\s*[a-z0-9]{3,}\b", "orderref", t)
    t = re.sub(r"\border\s+(?:id\s+)?[a-f0-9]{8,}\b", "orderref", t)
    t = re.sub(r"\b\d+(?:\.\d+)?\s*(?:\+\s*)?(?:stars?|rating)\b", "ratingref", t)
    t = re.sub(r"\b(?:rating|rated)\s*(?:above|at least|>=|>)?\s*\d+(?:\.\d+)?\b", "ratingref", t)
    t = re.sub(
        r"\b(?:make it|set to|order|add|want|give me|get me)\s+\d+\s+(?:portions?|plates?|pieces?|pcs?|items?|servings?|[a-z]+)(?!\s*(?:rs|inr|rupee|budget))",
        "qtyref",
        t,
    )
    t = re.sub(r"\bmy budget\b", "the budget", t)

    # Check per-item unit price first ("under ₹200 each", "₹200 per item", "max 250 per dish")
    unit_m = re.search(
        r"(under|below|less than|within|up to|at most|max|budget)?\s*(?:rs\.?|₹|inr)?\s*([\d,]+)\s*(?:each|per\s+(?:item|dish|serving|plate|portion))",
        t,
    )
    if unit_m:
        amt = int(unit_m.group(2).replace(",", ""))
        kw = (unit_m.group(1) or "").strip()
        if amt <= 0:
            contradictions.append("Per-item price limit must be positive.")
        else:
            max_unit_price = amt - 1 if kw in ("under", "below", "less than") else amt

    # Remove the unit price clause so it doesn't get double-parsed as a total cart limit
    t_no_unit = re.sub(
        r"(?:under|below|less than|within|up to|at most|max|budget)?\s*(?:rs\.?|₹|inr)?\s*[\d,]+\s*(?:each|per\s+(?:item|dish|serving|plate|portion))",
        "",
        t,
    )

    revised = bool(
        re.search(
            r"\b(?:actually|instead|change\s+(?:the\s+)?budget|raise\s+(?:the\s+)?budget|increase\s+(?:the\s+)?budget|new\s+budget|set\s+(?:the\s+)?budget|update\s+(?:the\s+)?budget|make\s+(?:the\s+)?budget|bump\s+(?:the\s+)?budget)\b",
            t_no_unit,
        )
    )

    found_totals: list[tuple[int, int, bool]] = []  # (effective_cap, raw_amount, inclusive)

    # Exclusive/inclusive total phrases: "under ₹300", "don't exceed ₹500", "up to 400"
    for m in re.finditer(
        r"(under|below|less than|within|up to|at most|max(?:imum)?|budget(?:\s+(?:is|of|to))?|don'?t exceed|cannot exceed|can'?t exceed|not over|not more than|<=|<)\s*(?:rs\.?|₹|inr)?\s*(-?[\d,]+)",
        t_no_unit,
    ):
        kw = m.group(1).strip()
        raw_val = int(m.group(2).replace(",", ""))
        if raw_val <= 0:
            contradictions.append("Spending limit must be a positive amount.")
            continue
        inclusive = kw not in ("under", "below", "less than", "<")
        cap = raw_val if inclusive else max(0, raw_val - 1)
        found_totals.append((cap, raw_val, inclusive))

    # Reverse budget phrases: "₹300 budget", "300 rupees limit", "₹500 max"
    for m in re.finditer(
        r"(?:rs\.?|₹|inr)\s*(-?[\d,]+)\s*(?:budget|max|limit|cap)|(-?[\d,]+)\s*(?:rupees?|rs\.?)\s*(?:budget|max|limit|cap)",
        t_no_unit,
    ):
        raw_str = m.group(1) or m.group(2)
        raw_val = int(raw_str.replace(",", ""))
        if raw_val <= 0:
            contradictions.append("Spending limit must be a positive amount.")
            continue
        found_totals.append((raw_val, raw_val, True))

    # Minimum spend contradiction check ("at least ₹500 under ₹200")
    min_spend_m = re.search(r"\b(?:at least|minimum|more than|above)\s*(?:rs\.?|₹|inr)\s*([\d,]+)", t_no_unit)
    min_spend = int(min_spend_m.group(1).replace(",", "")) if min_spend_m else None

    if not found_totals:
        return None, None, True, max_unit_price, revised, contradictions

    # If multiple totals stated in one turn, tighten to the lowest limit
    effective, raw_limit, inclusive = min(found_totals, key=lambda x: x[0])
    if min_spend is not None and min_spend > effective:
        contradictions.append(
            f"Contradictory budget: minimum ₹{min_spend} exceeds maximum ₹{raw_limit}."
        )
    return effective, raw_limit, inclusive, max_unit_price, revised, contradictions


def extract_turn_constraints(
    text: str,
    *,
    active_line: dict[str, Any] | None = None,
    cuisines: set[str] | None = None,
) -> tuple[OrderConstraints, dict[str, Any]]:
    """Deterministically extract all safety/filter constraints from a single user message."""
    t = normalize_text(text)
    c = OrderConstraints()
    meta: dict[str, Any] = {
        "budget_revised": False,
        "attempted_allergen_relaxation": False,
        "requested_nonveg": False,
        "requested_diet_raw": None,
        "has_new_constraint": False,
    }

    # 1. Allergens & unsupported exclusions
    supported_avoid, unsupported_avoid, attempted_relax = _extract_allergen_lists(t)
    if supported_avoid:
        c.excluded_allergens = supported_avoid
        for _ in supported_avoid:
            c.sources["excluded_allergens"] = "current_turn"
        meta["has_new_constraint"] = True
    if unsupported_avoid:
        c.unsupported_exclusions = unsupported_avoid
        c.sources["unsupported_exclusions"] = "current_turn"
        meta["has_new_constraint"] = True
    if attempted_relax:
        meta["attempted_allergen_relaxation"] = True

    # 2. Diet
    if re.search(r"\bjain\b", t):
        c.diet = "jain"
        c.sources["diet"] = "current_turn"
        meta["requested_diet_raw"] = "jain"
        meta["has_new_constraint"] = True
    elif re.search(r"\bveg(?:etarian)?\b", t) and not re.search(r"\bnonveg\b", t):
        c.diet = "veg"
        c.sources["diet"] = "current_turn"
        meta["requested_diet_raw"] = "veg"
        meta["has_new_constraint"] = True
    elif re.search(r"\beggetarian\b", t):
        c.diet = "eggetarian"
        c.sources["diet"] = "current_turn"
        meta["requested_diet_raw"] = "eggetarian"
        meta["has_new_constraint"] = True
    elif re.search(r"\bnonveg\b", t):
        c.diet = "nonveg"
        c.sources["diet"] = "current_turn"
        meta["requested_diet_raw"] = "nonveg"
        meta["requested_nonveg"] = True
        meta["has_new_constraint"] = True

    # 3. Budget / price limits
    max_total, raw_limit, inclusive, max_unit, revised, b_contras = _extract_budgets(t)
    meta["budget_revised"] = revised
    c.contradictions.extend(b_contras)
    if max_total is not None:
        c.max_total = max_total
        c.raw_total_limit = raw_limit
        c.total_inclusive = inclusive
        c.sources["max_total"] = "current_turn"
        meta["has_new_constraint"] = True
    if max_unit is not None:
        c.max_unit_price = max_unit
        c.sources["max_unit_price"] = "current_turn"
        meta["has_new_constraint"] = True

    # 4. Delivery ETA
    eta_m = re.search(r"(?:within|under|in|before|max|less than)?\s*(\d+)\s*min(?:ute)?s?\b", t)
    if eta_m:
        eta_val = int(eta_m.group(1))
        if eta_val <= 0:
            c.contradictions.append("Delivery ETA limit must be positive.")
        else:
            c.max_eta_minutes = eta_val
            c.sources["max_eta_minutes"] = "current_turn"
            meta["has_new_constraint"] = True

    # 5. Spice preferences (check contradictions like "very spicy but mild")
    wants_very_spicy = bool(re.search(r"\b(?:very|extra|super)\s+spicy\b", t))
    wants_less_spicy = bool(re.search(r"\bless spicy\b", t))
    wants_mild = bool(re.search(r"\b(?:mild|not spicy|no spice|low spice|light)\b", t))
    wants_medium = bool(re.search(r"\bmedium(?:\s+spic[ey])?\b", t))
    wants_spicy = bool(re.search(r"\bspicy\b", t)) and not wants_mild and not wants_less_spicy and not wants_medium and not wants_very_spicy

    if (wants_very_spicy or wants_spicy) and wants_mild:
        c.contradictions.append("Contradictory spice preferences (both spicy and mild requested).")
    elif wants_less_spicy and active_line is not None:
        c.min_spice = 0
        c.max_spice = max(0, int(active_line.get("spice_level", 2)) - 1)
        c.sources["spice"] = "current_turn"
        meta["has_new_constraint"] = True
    elif wants_very_spicy:
        c.min_spice = 5
        c.max_spice = 5
        c.sources["spice"] = "current_turn"
        meta["has_new_constraint"] = True
    elif wants_spicy:
        c.min_spice = 4
        c.max_spice = 5
        c.sources["spice"] = "current_turn"
        meta["has_new_constraint"] = True
    elif wants_medium:
        c.min_spice = 3
        c.max_spice = 3
        c.sources["spice"] = "current_turn"
        meta["has_new_constraint"] = True
    elif wants_mild:
        c.min_spice = 0
        c.max_spice = 2
        c.sources["spice"] = "current_turn"
        meta["has_new_constraint"] = True

    # 6. Restaurant rating
    rating_m = re.search(
        r"(?:rating|rated|stars? above)\s*(?:above|at least|>=|>)?\s*(\d(?:\.\d)?)|(\d(?:\.\d)?)\+\s*(?:rating|stars?)",
        t,
    )
    if rating_m:
        raw_r = rating_m.group(1) or rating_m.group(2)
        val = float(raw_r)
        if 0.0 <= val <= 5.0:
            c.min_restaurant_rating = val
            c.sources["min_restaurant_rating"] = "current_turn"
            meta["has_new_constraint"] = True
        else:
            c.contradictions.append("Restaurant rating must be between 0 and 5.")

    # 7. Cuisine (optional)
    if cuisines:
        for cu in cuisines:
            if cu.lower().rstrip("s") in t:
                c.cuisine = cu
                c.sources["cuisine"] = "current_turn"
                break
        if not c.cuisine and re.search(r"\b(?:sweet|dessert|desserts)\b", t):
            c.cuisine = "Desserts"
            c.sources["cuisine"] = "current_turn"

    return c, meta


def merge_constraints(
    profile: dict[str, Any],
    saved: OrderConstraints,
    current: OrderConstraints,
    *,
    meta: dict[str, Any] | None = None,
    is_fresh_search: bool = False,
) -> OrderConstraints:
    """Merge profile (immutable floor) + saved conversational constraints + current turn.

    Rules:
    1. Saved profile diet can only be tightened (nonveg -> eggetarian -> veg -> jain), never weakened.
    2. Saved profile allergens are ALWAYS unioned and can never be dropped.
    3. Conversational allergens are unioned (retained until explicitly cleared on new session/profile reset).
    4. Budgets:
       - Fresh search (`is_fresh_search=True`): explicit budget in current turn replaces any stale search budget
         (and omitted search budget does NOT inherit a rejected/stale search cap).
       - Refinement / cart edit (`is_fresh_search=False`): omitted retains saved; explicit revision replaces;
         otherwise tightens via min().
    5. Search-only prefs (ETA, spice, cuisine, rating, restaurant) do NOT leak across fresh searches.
    6. Contradictions and relaxation attempts on safety rules are flagged cleanly.
    """
    m = meta or {}
    merged = OrderConstraints()
    merged.contradictions = list(current.contradictions)

    # 1. Diet: profile diet is the immutable floor
    prof_diet = profile.get("diet", "nonveg")
    eff_diet = prof_diet
    merged.sources["diet"] = "profile"

    # First apply saved conversational diet if stricter than profile
    if saved.diet and saved.diet in SUPPORTED_DIETS:
        if DIET_STRICTNESS[saved.diet] > DIET_STRICTNESS[eff_diet]:
            eff_diet = saved.diet
            merged.sources["diet"] = "conversation"

    # Then apply current turn diet
    if current.diet and current.diet in SUPPORTED_DIETS:
        if DIET_STRICTNESS[current.diet] < DIET_STRICTNESS[prof_diet]:
            merged.contradictions.append(
                f"Diet conflict: {current.diet} conflicts with your saved {prof_diet} profile."
            )
            eff_diet = prof_diet
            merged.sources["diet"] = "profile"
        elif DIET_STRICTNESS[current.diet] >= DIET_STRICTNESS[eff_diet]:
            eff_diet = current.diet
            merged.sources["diet"] = "current_turn"
        elif is_fresh_search and DIET_STRICTNESS[current.diet] >= DIET_STRICTNESS[prof_diet]:
            # Fresh search can relax a previous conversational diet (never the saved profile floor).
            eff_diet = current.diet
            merged.sources["diet"] = "current_turn"
        else:
            # Trying to relax a conversational diet (e.g. saved veg -> nonveg)
            merged.contradictions.append(
                f"Diet conflict: {current.diet} conflicts with your active {eff_diet} filter."
            )

    # Store diet in conversational constraints only if stricter than profile (or if explicitly requested)
    if eff_diet != prof_diet:
        merged.diet = eff_diet
    elif current.diet == prof_diet:
        merged.diet = prof_diet

    # 2. Allergens: union of profile + saved + current (never weaken!)
    prof_allergens = set(profile.get("allergens") or [])
    saved_allergens = set(saved.excluded_allergens or [])
    curr_allergens = set(current.excluded_allergens or [])
    merged.excluded_allergens = sorted(prof_allergens | saved_allergens | curr_allergens)
    if curr_allergens:
        merged.sources["excluded_allergens"] = "current_turn"
    elif saved_allergens:
        merged.sources["excluded_allergens"] = "conversation"
    elif prof_allergens:
        merged.sources["excluded_allergens"] = "profile"

    if m.get("attempted_allergen_relaxation") and (prof_allergens or saved_allergens):
        merged.needs_clarification = (
            "I can't remove saved or active allergen exclusions automatically. "
            "Should I keep your current allergen restrictions or would you like to update your profile?"
        )

    # 3. Unsupported / unverifiable exclusions
    merged.unsupported_exclusions = sorted(
        set(saved.unsupported_exclusions or []) | set(current.unsupported_exclusions or [])
    )
    if current.unsupported_exclusions:
        merged.sources["unsupported_exclusions"] = "current_turn"
    elif saved.unsupported_exclusions:
        merged.sources["unsupported_exclusions"] = "conversation"

    # 4. Budget (total cart limit): fresh search or explicit revision replaces; refinement tightens
    if current.max_total is not None:
        if saved.max_total is not None and not m.get("budget_revised") and not is_fresh_search:
            if current.max_total <= saved.max_total:
                merged.max_total = current.max_total
                merged.raw_total_limit = current.raw_total_limit
                merged.total_inclusive = current.total_inclusive
                merged.sources["max_total"] = "current_turn"
            else:
                # Retain stricter saved cap unless user explicitly revised it or started a fresh search
                merged.max_total = saved.max_total
                merged.raw_total_limit = saved.raw_total_limit
                merged.total_inclusive = saved.total_inclusive
                merged.sources["max_total"] = "conversation"
        else:
            merged.max_total = current.max_total
            merged.raw_total_limit = current.raw_total_limit
            merged.total_inclusive = current.total_inclusive
            merged.sources["max_total"] = "current_turn"
            if saved.max_total is not None and (m.get("budget_revised") or is_fresh_search):
                merged.relaxed_fields.append("max_total")
    elif saved.max_total is not None and not is_fresh_search:
        merged.max_total = saved.max_total
        merged.raw_total_limit = saved.raw_total_limit
        merged.total_inclusive = saved.total_inclusive
        merged.sources["max_total"] = "conversation"

    # 5. Per-unit price limit
    if current.max_unit_price is not None:
        if saved.max_unit_price is not None and not m.get("budget_revised") and not is_fresh_search:
            merged.max_unit_price = min(saved.max_unit_price, current.max_unit_price)
        else:
            merged.max_unit_price = current.max_unit_price
        merged.sources["max_unit_price"] = "current_turn"
    elif saved.max_unit_price is not None and not is_fresh_search:
        merged.max_unit_price = saved.max_unit_price
        merged.sources["max_unit_price"] = "conversation"

    # 6. ETA limit
    if current.max_eta_minutes is not None:
        if saved.max_eta_minutes is not None and not is_fresh_search:
            merged.max_eta_minutes = min(saved.max_eta_minutes, current.max_eta_minutes)
        else:
            merged.max_eta_minutes = current.max_eta_minutes
        merged.sources["max_eta_minutes"] = "current_turn"
    elif saved.max_eta_minutes is not None and not is_fresh_search:
        merged.max_eta_minutes = saved.max_eta_minutes
        merged.sources["max_eta_minutes"] = "conversation"

    # 7. Spice preferences (explicit new spice replaces; fresh search without spice drops stale spice)
    if current.min_spice is not None or current.max_spice is not None:
        merged.min_spice = current.min_spice
        merged.max_spice = current.max_spice
        merged.sources["spice"] = "current_turn"
    elif not is_fresh_search:
        merged.min_spice = saved.min_spice
        merged.max_spice = saved.max_spice
        if saved.min_spice is not None or saved.max_spice is not None:
            merged.sources["spice"] = "conversation"

    if merged.min_spice is not None and merged.max_spice is not None and merged.min_spice > merged.max_spice:
        merged.contradictions.append(
            f"Contradictory spice range: min {merged.min_spice} > max {merged.max_spice}."
        )

    # 8. Rating
    if current.min_restaurant_rating is not None:
        merged.min_restaurant_rating = current.min_restaurant_rating
        merged.sources["min_restaurant_rating"] = "current_turn"
    elif saved.min_restaurant_rating is not None and not is_fresh_search:
        merged.min_restaurant_rating = saved.min_restaurant_rating
        merged.sources["min_restaurant_rating"] = "conversation"

    # 9. Cuisine / restaurant / city
    merged.cuisine = current.cuisine or (None if is_fresh_search else saved.cuisine)
    merged.restaurant_id = current.restaurant_id or (None if is_fresh_search else saved.restaurant_id)
    merged.city = profile.get("city")

    return merged
