"""Generalized dish name normalization and entity resolution indexed from the live catalogue.

Zero hardcoded dish lists: all exact, compact, token, and controlled fuzzy lookups are built
dynamically from commerce.D and commerce.R. Never silently substitutes an unrelated dish during
checkout or cancellation.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

_VARIANT_SUFFIX_RE = re.compile(r"\s*\(([^)]+)\)\s*$")

# Generalized Indian food spelling / transliteration folding (phonetic/orthographic, not dish lists)
_ORTHO_SUBS: tuple[tuple[str, str], ...] = (
    ("biriyani", "biryani"),
    ("briyani", "biryani"),
    ("biriani", "biryani"),
    ("pulav", "pulao"),
    ("pilaf", "pulao"),
    ("chappati", "chapati"),
    ("chapathi", "chapati"),
    ("parota", "paratha"),
    ("parotta", "paratha"),
    ("dosai", "dosa"),
    ("thosai", "dosa"),
    ("idly", "idli"),
    ("wadai", "vada"),
    ("bhajji", "bhaji"),
    ("bhaaji", "bhaji"),
    ("paav", "pav"),
    ("paani", "pani"),
    ("poori", "puri"),
    ("paneer", "paneer"),
    ("panir", "paneer"),
    ("makhni", "makhani"),
    ("korma", "korma"),
    ("khurma", "korma"),
    ("khichadi", "khichdi"),
    ("kichdi", "khichdi"),
    ("noodle", "noodles"),
    ("manchurian", "manchurian"),
    ("manchuria", "manchurian"),
)

_VARIANT_WORDS = {"regular", "large", "combo", "special", "small", "medium", "mini", "family", "jumbo", "half", "full"}


def _singularize_token(tok: str) -> str:
    """Gentle English/food plural normalization."""
    if tok in ("noodles", "desserts", "momos", "chole", "bhature", "fries", "tacos", "nachos"):
        return "noodles" if tok == "noodles" else tok.rstrip("s") if len(tok) > 4 else tok
    if len(tok) <= 3:
        return tok
    if tok.endswith("ies") and len(tok) > 4:
        return tok[:-3] + "y"
    if tok.endswith(("oes", "ses", "shes", "ches", "xes")):
        return tok[:-2]
    if tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def normalize_dish_text(text: str) -> str:
    """Unicode, case, punctuation, hyphen, whitespace, spelling, and plural normalization."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"[\-_/,.:;!?\"'`~@#]+", " ", s)
    s = re.sub(r"[^a-z0-9\s()]+", " ", s)
    s = " ".join(s.split())
    # Apply orthographic folding at word boundaries
    tokens = []
    for tok in s.replace("(", " ").replace(")", " ").split():
        for src, dst in _ORTHO_SUBS:
            if tok == src:
                tok = dst
                break
        tok = _singularize_token(tok)
        tokens.append(tok)
    return " ".join(tokens)


def compact_key(text: str) -> str:
    """Alphanumeric collapsed key ('Pani Puri' == 'panipuri' == 'pani-puri')."""
    return re.sub(r"[^a-z0-9]+", "", normalize_dish_text(text))


def base_dish_name(name: str) -> str:
    """Strip trailing variant descriptor such as '(Regular)', '(Combo)', '(Special)', '(Large)'."""
    return _VARIANT_SUFFIX_RE.sub("", name or "").strip()


def extract_variant(name_or_query: str) -> str | None:
    """Extract an explicit variant keyword if present in a dish name or query."""
    m = _VARIANT_SUFFIX_RE.search(name_or_query or "")
    if m:
        cand = m.group(1).strip().lower()
        if cand in _VARIANT_WORDS:
            return cand
    toks = re.findall(r"[a-z]+", (name_or_query or "").lower())
    for tok in toks:
        if tok in _VARIANT_WORDS:
            return tok
    return None


def _strip_variant_tokens(norm_text: str) -> str:
    return " ".join(t for t in norm_text.split() if t not in _VARIANT_WORDS)


_DIET_WORDS = ("veg", "egg", "chicken", "mutton", "fish", "prawn", "paneer", "beef", "pork", "jain")


def _fuzzy_diet_safe(q_ck: str, cand_ck: str) -> bool:
    """Prevent fuzzy matching from ever substituting one dietary/protein keyword for another
    (e.g. 'vegfriedrice' must NEVER fuzzy-match 'eggfriedrice')."""
    for w in _DIET_WORDS:
        q_has = q_ck.startswith(w) or (w in q_ck and len(w) >= 4)
        c_has = cand_ck.startswith(w) or (w in cand_ck and len(w) >= 4)
        if q_has != c_has:
            return False
    return True


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    # Use RapidFuzz when installed; fallback cleanly to stdlib SequenceMatcher
    try:
        from rapidfuzz import fuzz  # type: ignore

        return max(fuzz.ratio(a, b), fuzz.WRatio(a, b) * 0.96) / 100.0
    except Exception:
        return difflib.SequenceMatcher(None, a, b).ratio()


def _edit_distance(a: str, b: str) -> int:
    if abs(len(a) - len(b)) > 3:
        return 4
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = curr
    return prev[-1]


@dataclass
class DishResolution:
    status: Literal["exact", "ambiguous", "not_found"]
    source: Literal["cart", "order", "recommendations", "catalogue", "none"] = "none"
    matches: list[dict[str, Any]] = field(default_factory=list)
    base_name: str | None = None
    matched_query: str = ""
    variant_requested: str | None = None
    is_fuzzy: bool = False
    confidence: float = 0.0

    @property
    def single(self) -> dict[str, Any] | None:
        return self.matches[0] if len(self.matches) == 1 else None

    @property
    def distinct_base_names(self) -> list[str]:
        seen: list[str] = []
        for m in self.matches:
            bn = base_dish_name(m.get("name", ""))
            if bn and bn not in seen:
                seen.append(bn)
        return seen


# Non-dish noise tokens stripped when scanning a full user sentence for a dish reference
_SENTENCE_STOP_WORDS = {
    "i", "me", "my", "mine", "we", "our", "you", "your", "the", "a", "an", "is", "are", "was",
    "were", "be", "to", "of", "in", "on", "at", "for", "from", "with", "without", "and", "or",
    "but", "please", "can", "could", "would", "will", "shall", "should", "do", "does", "did",
    "want", "need", "like", "love", "crave", "craving", "get", "give", "show", "find", "search",
    "suggest", "recommend", "pick", "choose", "select", "add", "put", "order", "orders", "ordered",
    "place", "placed", "proceed", "checkout", "confirm", "book", "go", "ahead", "this", "that",
    "it", "them", "these", "those", "cart", "basket", "bag", "total", "amount", "bill", "price",
    "cost", "budget", "under", "below", "within", "upto", "up", "max", "min", "minute", "minutes",
    "delivery", "delivered", "eta", "status", "track", "where", "cancel", "stop", "remove", "delete",
    "clear", "empty", "replace", "swap", "change", "update", "make", "set", "double", "more", "less",
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "ek", "do",
    "teen", "chaar", "char", "paanch", "panch", "das", "veg", "vegetarian", "nonveg", "jain",
    "eggetarian", "spicy", "mild", "light", "medium", "very", "extra", "super", "sweet", "allergic",
    "allergy", "allergens", "avoid", "no", "not", "dont", "don't", "actually", "instead", "also",
    "just", "only", "now", "right", "here", "there", "before", "after", "food", "meal", "dish",
    "option", "options", "item", "items", "something", "anything", "else", "different", "another",
    "latest", "last", "previous", "past", "recent", "first", "second", "third", "cheapest", "fastest",
    "best", "top", "rated", "rating", "rs", "inr", "rupee", "rupees", "mera", "karo", "kar", "hai",
    "nahi", "haan", "ha", "ji", "bhai", "yaar", "please", "thank", "thanks", "hi", "hello", "hey",
    "namaste", "help", "deliver", "free", "peanut", "dairy", "milk", "gluten", "wheat", "soy",
    "shellfish", "egg", "nut", "tree", "restaurant", "kitchen", "hotel", "shop", "store",
    "hyderabad", "bengaluru", "bangalore", "delhi", "mumbai", "chennai", "pune", "kolkata",
    "jaipur", "noida", "gurgaon", "gurugram", "ahmedabad", "kochi", "lucknow", "indore", "surat",
}


class DishIndex:
    """Dynamic normalized index over the live catalogue of dishes."""

    def __init__(self, dishes: dict[str, dict[str, Any]], restaurants: dict[str, dict[str, Any]]):
        self.dishes = dishes
        self.restaurants = restaurants
        self.by_compact_base: dict[str, list[str]] = {}
        self.by_compact_full: dict[str, list[str]] = {}
        self.by_norm_base: dict[str, str] = {}  # compact -> canonical display base name
        self.by_token_set: dict[frozenset[str], list[str]] = {}
        self.compact_keys: list[str] = []
        self.dish_tokens: dict[str, tuple[str, ...]] = {}

        for did, d in dishes.items():
            full_name = d.get("name", "")
            bn = base_dish_name(full_name)
            norm_b = normalize_dish_text(bn)
            ck_b = compact_key(bn)
            ck_f = compact_key(full_name)
            if ck_b:
                self.by_compact_base.setdefault(ck_b, []).append(did)
                self.by_norm_base.setdefault(ck_b, bn)
            if ck_f:
                self.by_compact_full.setdefault(ck_f, []).append(did)
            toks = tuple(t for t in norm_b.split() if t)
            if toks:
                self.dish_tokens[did] = toks
                self.by_token_set.setdefault(frozenset(toks), []).append(did)

        self.compact_keys = sorted(self.by_compact_base.keys(), key=lambda k: (-len(k), k))

    def _clean_query(self, text: str) -> str:
        """Extract the meaningful dish-phrase words from a sentence or raw dish name."""
        norm = normalize_dish_text(text)
        # Drop numbers / price tokens / pure stop words, preserving food words & compact words
        kept = [tok for tok in norm.split() if not tok.isdigit() and tok not in _SENTENCE_STOP_WORDS]
        return " ".join(kept)

    def _match_compact_in_text(self, norm_sentence: str, candidates: dict[str, str]) -> list[tuple[str, str, bool]]:
        """Find longest matching dish compact keys inside a normalized sentence.

        `candidates` maps compact_key -> canonical base name.
        Returns list of (compact_key, canonical_base_name, is_exact_span).
        """
        toks = norm_sentence.split()
        if not toks:
            return []
        hits: list[tuple[str, str, bool, int, int]] = []  # (ck, name, exact, start, end)
        n = len(toks)
        for start in range(n):
            acc = ""
            for end in range(start, min(n, start + 5)):
                tok = toks[end]
                if tok in _SENTENCE_STOP_WORDS or tok.isdigit():
                    if end == start:
                        break
                    break
                acc += tok
                if acc in candidates:
                    hits.append((acc, candidates[acc], True, start, end + 1))
        # Deduplicate keeping longest non-overlapping spans
        hits.sort(key=lambda h: (-(h[4] - h[3]), -len(h[0]), h[3]))
        selected: list[tuple[str, str, bool]] = []
        used_ranges: list[tuple[int, int]] = []
        seen_ck: set[str] = set()
        for ck, bn, exact, s, e in hits:
            if any(not (e <= us or s >= ue) for us, ue in used_ranges):
                continue
            if ck in seen_ck:
                continue
            seen_ck.add(ck)
            used_ranges.append((s, e))
            selected.append((ck, bn, exact))
        return selected

    def _match_items_list(
        self,
        raw_text: str,
        items: list[dict[str, Any]],
        source: Literal["cart", "order", "recommendations"],
        *,
        allow_fuzzy: bool = False,
        fuzzy_threshold: float = 0.88,
    ) -> DishResolution | None:
        if not items:
            return None
        norm_full = normalize_dish_text(raw_text)
        cleaned = self._clean_query(raw_text)
        variant_req = extract_variant(raw_text)
        cleaned_novar = _strip_variant_tokens(cleaned)
        if not cleaned_novar:
            return None
        q_ck = compact_key(cleaned_novar)

        # Build local compact map of candidate items
        local_map: dict[str, str] = {}
        for it in items:
            bn = base_dish_name(it.get("name", ""))
            ck = compact_key(bn)
            if ck:
                local_map[ck] = bn

        # 1. Exact/compact span match inside raw sentence
        span_hits = self._match_compact_in_text(norm_full, local_map)
        if span_hits:
            matched_cks = {h[0] for h in span_hits}
            matched = [it for it in items if compact_key(base_dish_name(it.get("name", ""))) in matched_cks]
            if variant_req:
                var_matched = [it for it in matched if extract_variant(it.get("name", "")) == variant_req]
                if var_matched:
                    matched = var_matched
            bns = sorted({base_dish_name(it.get("name", "")) for it in matched})
            return DishResolution(
                status="exact" if len(bns) == 1 else "ambiguous",
                source=source,
                matches=matched,
                base_name=bns[0] if len(bns) == 1 else None,
                matched_query=cleaned_novar,
                variant_requested=variant_req,
                is_fuzzy=False,
                confidence=1.0,
            )

        # 2. Direct compact key equality against cleaned query
        if q_ck in local_map:
            matched = [it for it in items if compact_key(base_dish_name(it.get("name", ""))) == q_ck]
            if variant_req:
                var_matched = [it for it in matched if extract_variant(it.get("name", "")) == variant_req]
                if var_matched:
                    matched = var_matched
            bn = local_map[q_ck]
            return DishResolution(
                status="exact",
                source=source,
                matches=matched,
                base_name=bn,
                matched_query=cleaned_novar,
                variant_requested=variant_req,
                is_fuzzy=False,
                confidence=0.98,
            )

        # 3. Controlled token subset match (e.g. "biryani" matching "Chicken Biryani")
        q_toks = set(cleaned_novar.split())
        if q_toks and any(len(t) >= 3 for t in q_toks):
            tok_matched = []
            for it in items:
                it_toks = set(_strip_variant_tokens(normalize_dish_text(base_dish_name(it.get("name", "")))).split())
                if q_toks.issubset(it_toks):
                    tok_matched.append(it)
            if tok_matched:
                bns = sorted({base_dish_name(it.get("name", "")) for it in tok_matched})
                return DishResolution(
                    status="exact" if len(bns) == 1 else "ambiguous",
                    source=source,
                    matches=tok_matched,
                    base_name=bns[0] if len(bns) == 1 else None,
                    matched_query=cleaned_novar,
                    variant_requested=variant_req,
                    is_fuzzy=False,
                    confidence=0.90 if len(bns) == 1 else 0.72,
                )

        # 4. Controlled fuzzy matching (never silently substitutes a different dish with weak similarity)
        if allow_fuzzy and len(q_ck) >= 5:
            best_score = 0.0
            best_ck = None
            for ck in local_map:
                if abs(len(ck) - len(q_ck)) > 2:
                    continue
                sim = _similarity(q_ck, ck)
                ed = _edit_distance(q_ck, ck)
                if sim >= fuzzy_threshold and ed <= 2 and sim > best_score:
                    best_score = sim
                    best_ck = ck
            if best_ck:
                matched = [it for it in items if compact_key(base_dish_name(it.get("name", ""))) == best_ck]
                return DishResolution(
                    status="exact",
                    source=source,
                    matches=matched,
                    base_name=local_map[best_ck],
                    matched_query=cleaned_novar,
                    variant_requested=variant_req,
                    is_fuzzy=True,
                    confidence=round(best_score, 3),
                )
        return None

    def extract_dish_mention(self, text: str, *, allow_fuzzy: bool = True, fuzzy_threshold: float = 0.85) -> DishResolution:
        """Identify which canonical catalogue dish(es) a sentence mentions (without city filtering)."""
        norm_full = normalize_dish_text(text)
        cleaned = self._clean_query(text)
        variant_req = extract_variant(text)
        cleaned_novar = _strip_variant_tokens(cleaned)

        # 1. Longest compact span match across full catalogue
        span_hits = self._match_compact_in_text(norm_full, self.by_norm_base)
        if span_hits:
            best_ck, best_bn, _ = span_hits[0]
            if len(span_hits) == 1:
                dids = self.by_compact_base.get(best_ck, [])
                matches = [self.dishes[d] for d in dids]
                if variant_req:
                    vm = [m for m in matches if extract_variant(m.get("name", "")) == variant_req]
                    if vm:
                        matches = vm
                return DishResolution(
                    status="exact",
                    source="catalogue",
                    matches=matches,
                    base_name=best_bn,
                    matched_query=best_ck,
                    variant_requested=variant_req,
                    is_fuzzy=False,
                    confidence=0.98,
                )
            # Multiple distinct dishes mentioned
            all_matches = [self.dishes[d] for ck, _, _ in span_hits for d in self.by_compact_base.get(ck, [])]
            return DishResolution(
                status="ambiguous",
                source="catalogue",
                matches=all_matches,
                base_name=None,
                matched_query=cleaned_novar,
                variant_requested=variant_req,
                is_fuzzy=False,
                confidence=0.75,
            )

        # 2. Direct compact key equality
        q_ck = compact_key(cleaned_novar)
        if q_ck and q_ck in self.by_compact_base:
            matches = [self.dishes[d] for d in self.by_compact_base[q_ck]]
            if variant_req:
                vm = [m for m in matches if extract_variant(m.get("name", "")) == variant_req]
                if vm:
                    matches = vm
            return DishResolution(
                status="exact",
                source="catalogue",
                matches=matches,
                base_name=self.by_norm_base[q_ck],
                matched_query=q_ck,
                variant_requested=variant_req,
                is_fuzzy=False,
                confidence=0.97,
            )

        # 3. Token-subset match across catalogue base names (e.g. "biryani", "dosa", "paneer")
        q_toks = [t for t in cleaned_novar.split() if len(t) >= 3]
        if q_toks:
            q_set = set(q_toks)
            matched_bases: dict[str, list[dict[str, Any]]] = {}
            for did, d_toks in self.dish_tokens.items():
                if q_set.issubset(set(d_toks)):
                    bn = base_dish_name(self.dishes[did]["name"])
                    matched_bases.setdefault(bn, []).append(self.dishes[did])
            if matched_bases:
                all_m = [m for lst in matched_bases.values() for m in lst]
                if variant_req:
                    vm = [m for m in all_m if extract_variant(m.get("name", "")) == variant_req]
                    if vm:
                        all_m = vm
                bns = sorted(matched_bases.keys())
                return DishResolution(
                    status="exact" if len(bns) == 1 else "ambiguous",
                    source="catalogue",
                    matches=all_m,
                    base_name=bns[0] if len(bns) == 1 else None,
                    matched_query=cleaned_novar,
                    variant_requested=variant_req,
                    is_fuzzy=False,
                    confidence=0.90 if len(bns) == 1 else 0.70,
                )

        # 3b. Compact-key substring match (e.g. 'chickenbiryani' in 'hyderabadichickenbiryani',
        # 'paneertikka' in 'paneertikkasalad') — never substitutes unrelated diet terms.
        if q_ck and len(q_ck) >= 6:
            sub_cks = [ck for ck in self.by_compact_base if q_ck in ck and _fuzzy_diet_safe(q_ck, ck)]
            if len(sub_cks) == 1:
                best_ck = sub_cks[0]
                matches = [self.dishes[d] for d in self.by_compact_base[best_ck]]
                if variant_req:
                    vm = [m for m in matches if extract_variant(m.get("name", "")) == variant_req]
                    if vm:
                        matches = vm
                return DishResolution(
                    status="exact",
                    source="catalogue",
                    matches=matches,
                    base_name=self.by_norm_base[best_ck],
                    matched_query=q_ck,
                    variant_requested=variant_req,
                    is_fuzzy=False,
                    confidence=0.92,
                )
            if len(sub_cks) > 1:
                amb_m = [self.dishes[d] for ck in sub_cks for d in self.by_compact_base[ck]]
                return DishResolution(
                    status="ambiguous",
                    source="catalogue",
                    matches=amb_m,
                    base_name=None,
                    matched_query=cleaned_novar,
                    variant_requested=variant_req,
                    is_fuzzy=False,
                    confidence=0.75,
                )

        # 4. Controlled fuzzy match against canonical compact keys (diet-word safe!)
        if allow_fuzzy and len(q_ck) >= 5:
            scored: list[tuple[float, int, str]] = []
            for ck in self.by_compact_base:
                if abs(len(ck) - len(q_ck)) > 2:
                    continue
                if not _fuzzy_diet_safe(q_ck, ck):
                    continue
                ed = _edit_distance(q_ck, ck)
                if ed > 2:
                    continue
                sim = _similarity(q_ck, ck)
                if sim >= fuzzy_threshold:
                    scored.append((sim, ed, ck))
            if not scored:
                toks = cleaned_novar.split()
                for span_len in (2, 1):
                    for i in range(max(0, len(toks) - span_len + 1)):
                        sub = "".join(toks[i : i + span_len])
                        if len(sub) < 5:
                            continue
                        for ck in self.by_compact_base:
                            if abs(len(ck) - len(sub)) > 2:
                                continue
                            if not _fuzzy_diet_safe(sub, ck):
                                continue
                            ed = _edit_distance(sub, ck)
                            if ed > 2:
                                continue
                            sim = _similarity(sub, ck)
                            if sim >= fuzzy_threshold:
                                scored.append((sim, ed, ck))
            if scored:
                scored.sort(key=lambda x: (-x[0], x[1], x[2]))
                best_sim, _, best_ck = scored[0]
                # If runner-up is virtually tied with a different dish, mark ambiguous!
                if len(scored) > 1 and scored[1][2] != best_ck and abs(scored[1][0] - best_sim) < 0.04:
                    amb_matches = [
                        self.dishes[d]
                        for _, _, ck in scored[:3]
                        for d in self.by_compact_base.get(ck, [])
                    ]
                    return DishResolution(
                        status="ambiguous",
                        source="catalogue",
                        matches=amb_matches,
                        base_name=None,
                        matched_query=cleaned_novar,
                        variant_requested=variant_req,
                        is_fuzzy=True,
                        confidence=round(best_sim, 3),
                    )
                matches = [self.dishes[d] for d in self.by_compact_base[best_ck]]
                if variant_req:
                    vm = [m for m in matches if extract_variant(m.get("name", "")) == variant_req]
                    if vm:
                        matches = vm
                return DishResolution(
                    status="exact",
                    source="catalogue",
                    matches=matches,
                    base_name=self.by_norm_base[best_ck],
                    matched_query=cleaned_novar,
                    variant_requested=variant_req,
                    is_fuzzy=True,
                    confidence=round(best_sim, 3),
                )

        return DishResolution(
            status="not_found",
            source="none",
            matches=[],
            matched_query=cleaned_novar,
            variant_requested=variant_req,
        )

    def resolve(
        self,
        text: str,
        *,
        cart_items: list[dict[str, Any]] | None = None,
        order_items: list[dict[str, Any]] | None = None,
        recommendations: list[dict[str, Any]] | None = None,
        filter_fn: Callable[[dict[str, Any]], bool] | None = None,
        allow_fuzzy: bool = True,
        allow_fuzzy_in_context: bool = False,
        fuzzy_threshold: float = 0.85,
        search_catalogue: bool = True,
    ) -> DishResolution:
        """Resolve a dish reference with strict priority:
        1. Existing cart items
        2. Active/recent order items
        3. Previously displayed recommendations
        4. Live catalogue dishes
        """
        if cart_items:
            hit = self._match_items_list(
                text, cart_items, "cart", allow_fuzzy=allow_fuzzy_in_context, fuzzy_threshold=0.88
            )
            if hit:
                return hit

        if order_items:
            hit = self._match_items_list(
                text, order_items, "order", allow_fuzzy=allow_fuzzy_in_context, fuzzy_threshold=0.88
            )
            if hit:
                return hit

        if recommendations:
            hit = self._match_items_list(
                text, recommendations, "recommendations", allow_fuzzy=allow_fuzzy, fuzzy_threshold=fuzzy_threshold
            )
            if hit:
                return hit

        if not search_catalogue:
            return DishResolution(status="not_found", source="none", matched_query=self._clean_query(text))

        res = self.extract_dish_mention(text, allow_fuzzy=allow_fuzzy, fuzzy_threshold=fuzzy_threshold)
        if filter_fn and res.matches:
            filtered = [m for m in res.matches if filter_fn(m)]
            if filtered:
                res.matches = filtered
                bns = sorted({base_dish_name(m.get("name", "")) for m in filtered})
                res.status = "exact" if len(bns) == 1 else "ambiguous"
                res.base_name = bns[0] if len(bns) == 1 else None
            else:
                res.matches = []
                res.status = "not_found"
        return res

    def matching_base_tokens(self, text: str) -> list[str]:
        """Return canonical tokens for the dish referenced in `text` (useful for search_restaurants)."""
        res = self.extract_dish_mention(text, allow_fuzzy=True, fuzzy_threshold=0.86)
        if res.status == "exact" and res.base_name:
            return [w for w in normalize_dish_text(res.base_name).split() if len(w) >= 2]
        return []
