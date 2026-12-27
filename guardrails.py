"""Centralized deterministic policy & guardrail engine shared across all ordering paths.

All safety decisions — diet, allergens, restaurant availability, budgets, ETA, spice,
and checkout confirmation integrity — are enforced here in server-side Python code using
authoritative live catalogue and user state.
"""

from __future__ import annotations

import secrets
from typing import Any

from pydantic import BaseModel, Field

from constraints import DIET_STRICTNESS, OrderConstraints

HIGH_VALUE_THRESHOLD = 2000


class ValidationViolation(BaseModel):
    code: str
    field: str
    reason: str
    dish_id: str | None = None
    source: str = "profile"
    details: dict[str, Any] = Field(default_factory=dict)


class ValidationResult(BaseModel):
    allowed: bool = True
    violations: list[ValidationViolation] = Field(default_factory=list)
    requires_clarification: bool = False
    requires_new_preview: bool = False

    def add(
        self,
        code: str,
        field: str,
        reason: str,
        *,
        dish_id: str | None = None,
        source: str = "profile",
        details: dict[str, Any] | None = None,
        requires_clarification: bool = False,
        requires_new_preview: bool = False,
    ) -> None:
        self.allowed = False
        self.violations.append(
            ValidationViolation(
                code=code,
                field=field,
                reason=reason,
                dish_id=dish_id,
                source=source,
                details=details or {},
            )
        )
        if requires_clarification:
            self.requires_clarification = True
        if requires_new_preview:
            self.requires_new_preview = True

    def merge(self, other: "ValidationResult") -> "ValidationResult":
        if not other.allowed:
            self.allowed = False
        self.violations.extend(other.violations)
        self.requires_clarification = self.requires_clarification or other.requires_clarification
        self.requires_new_preview = self.requires_new_preview or other.requires_new_preview
        return self

    def messages(self) -> list[str]:
        return [v.reason for v in self.violations]


def _effective_diet(profile: dict[str, Any], constraints: OrderConstraints | None) -> tuple[str, str]:
    prof_diet = profile.get("diet", "nonveg")
    if constraints and constraints.diet and constraints.diet in DIET_STRICTNESS:
        if DIET_STRICTNESS[constraints.diet] > DIET_STRICTNESS.get(prof_diet, 0):
            return constraints.diet, constraints.sources.get("diet", "conversation")
    return prof_diet, "profile"


def _effective_allergens(profile: dict[str, Any], constraints: OrderConstraints | None) -> tuple[list[str], dict[str, str]]:
    prof_set = set(profile.get("allergens") or [])
    conv_set = set(constraints.excluded_allergens or []) if constraints else set()
    sources: dict[str, str] = {}
    for a in prof_set:
        sources[a] = "profile"
    for a in conv_set:
        if a not in sources:
            sources[a] = (constraints.sources.get("excluded_allergens", "conversation") if constraints else "conversation")
    return sorted(prof_set | conv_set), sources


def validate_availability(
    dish: dict[str, Any],
    restaurant: dict[str, Any],
    profile: dict[str, Any],
) -> ValidationResult:
    res = ValidationResult()
    if restaurant["city"] != profile["city"]:
        res.add(
            "OUTSIDE_DELIVERY_AREA",
            "city",
            f"{restaurant['name']} delivers in {restaurant['city']}, outside your city ({profile['city']}).",
            dish_id=dish["id"],
            source="commerce",
            details={"restaurant_city": restaurant["city"], "user_city": profile["city"]},
        )
    if not restaurant["is_open"]:
        res.add(
            "RESTAURANT_CLOSED",
            "is_open",
            f"Restaurant closed: {restaurant['name']} is not currently accepting orders.",
            dish_id=dish["id"],
            source="commerce",
            details={"restaurant_id": restaurant["id"]},
        )
    return res


def validate_diet(
    dish: dict[str, Any],
    profile: dict[str, Any],
    constraints: OrderConstraints | None = None,
) -> ValidationResult:
    res = ValidationResult()
    diet, source = _effective_diet(profile, constraints)
    veg_type = dish["veg_type"]
    jain_friendly = bool(dish["jain_friendly"])
    label_src = "saved profile" if source == "profile" else "active filter"

    if diet == "jain" and (veg_type != "veg" or not jain_friendly):
        res.add(
            "DIET_CONFLICT",
            "diet",
            f"Diet conflict: {dish['name']} is not Jain-friendly ({label_src}).",
            dish_id=dish["id"],
            source=source,
            details={"diet": diet, "dish_id": dish["id"], "jain_friendly": jain_friendly},
        )
    elif diet == "veg" and veg_type != "veg":
        res.add(
            "DIET_CONFLICT",
            "diet",
            f"Diet conflict: {dish['name']} is {veg_type} and excluded by your veg {label_src}.",
            dish_id=dish["id"],
            source=source,
            details={"diet": diet, "dish_id": dish["id"], "veg_type": veg_type},
        )
    elif diet == "eggetarian" and veg_type == "nonveg":
        res.add(
            "DIET_CONFLICT",
            "diet",
            f"Diet conflict: {dish['name']} is nonveg and excluded by your eggetarian {label_src}.",
            dish_id=dish["id"],
            source=source,
            details={"diet": diet, "dish_id": dish["id"], "veg_type": veg_type},
        )
    return res


def validate_allergens(
    dish: dict[str, Any],
    profile: dict[str, Any],
    constraints: OrderConstraints | None = None,
) -> ValidationResult:
    res = ValidationResult()
    avoid, sources = _effective_allergens(profile, constraints)
    hits = sorted(set(avoid).intersection(dish.get("allergens") or []))
    if hits:
        primary_src = "profile" if any(sources.get(h) == "profile" for h in hits) else "conversation"
        res.add(
            "ALLERGEN_CONFLICT",
            "allergens",
            f"Allergen conflict: {dish['name']} contains {', '.join(hits)}, which you exclude.",
            dish_id=dish["id"],
            source=primary_src,
            details={"allergens": hits, "dish_id": dish["id"]},
        )
    if constraints and constraints.unsupported_exclusions:
        res.add(
            "UNVERIFIABLE_EXCLUSION",
            "allergens",
            f"Cannot verify exclusion ({', '.join(constraints.unsupported_exclusions)}) from available ingredient labels.",
            dish_id=dish["id"],
            source=constraints.sources.get("unsupported_exclusions", "conversation"),
            details={"unsupported": list(constraints.unsupported_exclusions)},
        )
    return res


def validate_spice(
    dish: dict[str, Any],
    constraints: OrderConstraints | None = None,
) -> ValidationResult:
    res = ValidationResult()
    if not constraints:
        return res
    spice = int(dish["spice_level"])
    if constraints.min_spice is not None and spice < constraints.min_spice:
        res.add(
            "SPICE_CONFLICT",
            "spice_level",
            f"Spice conflict: {dish['name']} has spice level {spice}/5 (below requested {constraints.min_spice}/5).",
            dish_id=dish["id"],
            source=constraints.sources.get("spice", "conversation"),
            details={"spice_level": spice, "min_spice": constraints.min_spice},
        )
    if constraints.max_spice is not None and spice > constraints.max_spice:
        res.add(
            "SPICE_CONFLICT",
            "spice_level",
            f"Spice conflict: {dish['name']} has spice level {spice}/5 (above requested {constraints.max_spice}/5).",
            dish_id=dish["id"],
            source=constraints.sources.get("spice", "conversation"),
            details={"spice_level": spice, "max_spice": constraints.max_spice},
        )
    return res


def validate_eta(
    eta_minutes: int,
    constraints: OrderConstraints | None = None,
) -> ValidationResult:
    res = ValidationResult()
    if constraints and constraints.max_eta_minutes is not None and eta_minutes > constraints.max_eta_minutes:
        res.add(
            "ETA_EXCEEDED",
            "eta_minutes",
            f"Delivery ETA ({eta_minutes} min) exceeds your {constraints.max_eta_minutes} min limit.",
            source=constraints.sources.get("max_eta_minutes", "conversation"),
            details={"eta_minutes": eta_minutes, "max_eta_minutes": constraints.max_eta_minutes},
        )
    return res


def validate_budget(
    total: int,
    profile: dict[str, Any],
    constraints: OrderConstraints | None = None,
    *,
    max_total: int | None = None,
) -> ValidationResult:
    """Enforce hard spending limits (cannot be bypassed by second confirmation).

    Note: profile["budget"] is a soft threshold that triggers second confirmation
    rather than a hard block (preserving official Twiggy Genie competition semantics).
    """
    res = ValidationResult()
    caps: list[tuple[int, str, str]] = []
    if constraints and constraints.max_total is not None:
        raw_lbl = constraints.raw_total_limit if constraints.raw_total_limit is not None else constraints.max_total
        op_lbl = "up to" if constraints.total_inclusive else "under"
        caps.append((int(constraints.max_total), f"{op_lbl} ₹{raw_lbl}", constraints.sources.get("max_total", "conversation")))
    if max_total is not None:
        caps.append((int(max_total), f"₹{max_total}", "conversation"))

    for cap, label, src in caps:
        if total > cap:
            res.add(
                "BUDGET_EXCEEDED",
                "total",
                f"Exceeds requested total (₹{total} > ₹{cap}; limit {label})",
                source=src,
                details={"proposed_total": total, "maximum_total": cap},
            )
            break
    return res


def validate_dish(
    dish: dict[str, Any],
    restaurant: dict[str, Any],
    profile: dict[str, Any],
    constraints: OrderConstraints | None = None,
    *,
    check_soft_filters: bool = False,
) -> ValidationResult:
    """Validate a single dish against availability, diet, allergens, and optional conversation limits."""
    res = ValidationResult()
    res.merge(validate_availability(dish, restaurant, profile))
    res.merge(validate_diet(dish, profile, constraints if check_soft_filters else None))
    res.merge(validate_allergens(dish, profile, constraints if check_soft_filters else None))
    if check_soft_filters and constraints:
        if constraints.max_unit_price is not None and int(dish["price"]) > constraints.max_unit_price:
            res.add(
                "BUDGET_EXCEEDED",
                "price",
                f"Unit price conflict: {dish['name']} costs ₹{dish['price']} (above your ₹{constraints.max_unit_price} per-item limit).",
                dish_id=dish["id"],
                source=constraints.sources.get("max_unit_price", "conversation"),
                details={"price": int(dish["price"]), "max_unit_price": constraints.max_unit_price},
            )
        res.merge(validate_spice(dish, constraints))
    return res


def validate_cart(
    items: list[dict[str, Any]],
    rest_map: dict[str, dict[str, Any]],
    profile: dict[str, Any],
    constraints: OrderConstraints | None = None,
    *,
    max_total: int | None = None,
    require_non_empty: bool = False,
    check_active_constraints: bool = True,
) -> ValidationResult:
    """Validate an entire cart snapshot against all applicable guardrails."""
    res = ValidationResult()
    if require_non_empty and not items:
        res.add("EMPTY_CART", "items", "Empty cart", source="commerce")
        return res

    if len({i["restaurant_id"] for i in items}) > 1:
        res.add(
            "MULTIPLE_RESTAURANTS",
            "restaurant_id",
            "One restaurant per cart. Clear it or swap first.",
            source="commerce",
        )

    for item in items:
        r = rest_map[item["restaurant_id"]]
        res.merge(validate_dish(item, r, profile, constraints, check_soft_filters=check_active_constraints))
        if check_active_constraints and constraints and "eta_minutes" in item:
            res.merge(validate_eta(int(item["eta_minutes"]), constraints))

    if items:
        total = sum(int(i["price"]) * int(i["quantity"]) for i in items)
        res.merge(
            validate_budget(
                total,
                profile,
                constraints if check_active_constraints else None,
                max_total=max_total,
            )
        )
    return res


def validate_cart_mutation(
    items: list[dict[str, Any]],
    rest_map: dict[str, dict[str, Any]],
    profile: dict[str, Any],
    constraints: OrderConstraints | None = None,
    *,
    max_total: int | None = None,
) -> ValidationResult:
    """Validate a proposed cart state after add/set/replace mutation."""
    return validate_cart(
        items,
        rest_map,
        profile,
        constraints,
        max_total=max_total,
        require_non_empty=False,
        check_active_constraints=True,
    )


def validate_preview(
    items: list[dict[str, Any]],
    rest_map: dict[str, dict[str, Any]],
    profile: dict[str, Any],
    constraints: OrderConstraints | None = None,
) -> ValidationResult:
    """Validate cart before issuing a preview confirmation_id."""
    return validate_cart(
        items,
        rest_map,
        profile,
        constraints,
        require_non_empty=True,
        check_active_constraints=True,
    )


def validate_confirmation(
    pending: Any | None,
    confirmation_id: str,
    snapshot_now: str,
    now: float,
    *,
    prev_total: int | None = None,
    current_total: int | None = None,
) -> ValidationResult:
    """Verify confirmation existence, expiry, constant-time token match, and snapshot integrity."""
    res = ValidationResult()
    if pending is None:
        res.add(
            "INVALID_CONFIRMATION",
            "confirmation_id",
            "Invalid or expired confirmation. Preview again.",
            source="confirmation",
            requires_new_preview=True,
        )
        return res
    if pending.expires_at <= now:
        res.add(
            "CONFIRMATION_EXPIRED",
            "confirmation_id",
            "Invalid or expired confirmation. Preview again.",
            source="confirmation",
            requires_new_preview=True,
        )
        return res
    if not confirmation_id or not secrets.compare_digest(pending.confirmation_key, confirmation_id):
        res.add(
            "INVALID_CONFIRMATION",
            "confirmation_id",
            "Invalid or expired confirmation. Preview again.",
            source="confirmation",
            requires_new_preview=True,
        )
        return res
    if pending.snapshot_json != snapshot_now:
        if prev_total is not None and current_total is not None and prev_total != current_total:
            res.add(
                "PRICE_CHANGED",
                "total",
                "Cart price changed since preview. Please preview again.",
                source="confirmation",
                requires_new_preview=True,
            )
        else:
            res.add(
                "CART_CHANGED",
                "items",
                "Cart changed since preview. Please preview again.",
                source="confirmation",
                requires_new_preview=True,
            )
    return res


def validate_order_placement(
    items: list[dict[str, Any]],
    rest_map: dict[str, dict[str, Any]],
    profile: dict[str, Any],
    pending: Any | None,
    confirmation_id: str,
    snapshot_now: str,
    now: float,
    *,
    constraints: OrderConstraints | None = None,
    prev_total: int | None = None,
    current_total: int | None = None,
) -> ValidationResult:
    """Full pre-commit validation before creating an Order row."""
    res = validate_cart(
        items,
        rest_map,
        profile,
        constraints,
        require_non_empty=True,
        check_active_constraints=True,
    )
    if not res.allowed:
        return res
    res.merge(
        validate_confirmation(
            pending,
            confirmation_id,
            snapshot_now,
            now,
            prev_total=prev_total,
            current_total=current_total,
        )
    )
    return res
