"""Phase 13 regression tests: generalized dynamic dish normalization & entity resolution."""

from __future__ import annotations

import pytest

from commerce import D, R
from genie.dishes import DishIndex, base_dish_name, compact_key, normalize_dish_text

IDX = DishIndex(D, R)


@pytest.mark.parametrize("raw,expected_compact", [
    ("Pani Puri", "panipuri"),
    ("panipuri", "panipuri"),
    ("pani-puri", "panipuri"),
    ("PANI   PURI", "panipuri"),
    ("pavbhaji", "pavbhaji"),
    ("pav-bhaji", "pavbhaji"),
    ("Pav Bhaji", "pavbhaji"),
    ("masaladosa", "masaladosa"),
    ("Masala Dosa", "masaladosa"),
    ("chickenbiryani", "chickenbiryani"),
    ("Chicken Biriyani", "chickenbiryani"),
    ("butterchicken", "butterchicken"),
    ("paneertikka", "paneertikka"),
    ("vegfriedrice", "vegfriedrice"),
    ("dosas", "dosa"),
])
def test_compact_key_and_normalization_variants(raw: str, expected_compact: str):
    assert compact_key(raw) == expected_compact


def test_unicode_and_variant_stripping():
    assert normalize_dish_text("Pani\u00a0Puri!!") == "pani puri"
    assert base_dish_name("Pani Puri (Special)") == "Pani Puri"
    assert base_dish_name("Masala Dosa (Combo)") == "Masala Dosa"
    assert base_dish_name("Bhel Puri") == "Bhel Puri"


@pytest.mark.parametrize("query,expected_base", [
    ("panipuri", "Pani Puri"),
    ("Place panipuri order", "Pani Puri"),
    ("pani-puri", "Pani Puri"),
    ("pavbhaji", "Pav Bhaji"),
    ("masaladosa", "Masala Dosa"),
    ("chickenbiryani", "Hyderabadi Chicken Biryani"),
    ("chicken biriyani", "Hyderabadi Chicken Biryani"),
    ("butterchicken", "Butter Chicken"),
    ("paneertikka", "Paneer Tikka Salad"),
])
def test_catalogue_resolution_across_spellings(query: str, expected_base: str):
    res = IDX.extract_dish_mention(query, allow_fuzzy=True)
    assert res.status == "exact"
    assert res.base_name is not None
    assert compact_key(res.base_name) == compact_key(expected_base)


def test_fuzzy_never_substitutes_veg_with_egg():
    # 'Veg Fried Rice' is not in the catalogue; must NEVER silently fuzzy-match 'Egg Fried Rice'
    res = IDX.extract_dish_mention("vegfriedrice", allow_fuzzy=True)
    assert res.status == "not_found" or "egg" not in (res.base_name or "").lower()


def test_fuzzy_resolution_handles_minor_typos_without_substituting_unrelated():
    typo = IDX.extract_dish_mention("panepuri", allow_fuzzy=True)
    assert typo.status == "exact"
    assert compact_key(typo.base_name or "") == "panipuri"
    assert typo.is_fuzzy is True

    # Unknown nonsense must NOT match an unrelated dish!
    unk = IDX.extract_dish_mention("zxqvwerty noodlefish", allow_fuzzy=True)
    assert unk.status == "not_found"
    assert unk.matches == []


def test_resolution_priority_cart_before_catalogue():
    cart_items = [{"id": "D2721", "name": "Pani Puri (Special)", "price": 92}]
    recs = [{"id": "D2710", "name": "Pav Bhaji (Special)", "price": 138}]
    res = IDX.resolve("Place panipuri order", cart_items=cart_items, recommendations=recs, allow_fuzzy_in_context=False)
    assert res.status == "exact"
    assert res.source == "cart"
    assert res.matches[0]["id"] == "D2721"


def test_resolution_priority_recommendations_before_catalogue():
    recs = [{"id": "D2721", "name": "Pani Puri (Special)", "price": 92}]
    res = IDX.resolve("panipuri", recommendations=recs)
    assert res.status == "exact"
    assert res.source == "recommendations"
    assert res.matches[0]["id"] == "D2721"


def test_no_fuzzy_substitution_in_checkout_or_cancel_context():
    cart_items = [{"id": "D2710", "name": "Pav Bhaji (Special)", "price": 138}]
    res = IDX.resolve("Place panipuri order", cart_items=cart_items, allow_fuzzy_in_context=False, search_catalogue=False)
    assert res.status == "not_found"


def test_ambiguous_multi_dish_sentence_is_flagged():
    res = IDX.extract_dish_mention("pani puri and pav bhaji", allow_fuzzy=False)
    assert res.status == "ambiguous"
    assert len(res.distinct_base_names) >= 2
