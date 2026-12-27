"""Unit & policy guardrail tests using an isolated DB and controlled clock (no server needed)."""

import concurrent.futures
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

tmp = tempfile.TemporaryDirectory()
os.environ["DB"] = str(Path(tmp.name) / "private.db")
os.environ.pop("DATABASE_URL", None)

import commerce as c  # noqa: E402
from db import UserRow, read_session  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

INJECTED_IDS = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]


def _new_user(city="Bengaluru", diet="veg", allergens=None, budget=500):
    c.create(c.Profile(city=city, diet=diet, allergens=allergens or [], budget=budget))
    with read_session() as s:
        u = s.execute(select(func.max(UserRow.id))).scalar_one()
    c.uid.set(u)
    return u


class Policy(unittest.TestCase):
    def setUp(self):
        self.u = _new_user(city="Bengaluru", diet="veg", allergens=[], budget=500)
        c.add_to_cart("D0001")

    def test_expired_confirmation(self):
        p = c.preview_order()
        with patch("commerce.time.time", return_value=p.expires_at):
            with self.assertRaises(ValueError):
                c.place_order(p.confirmation_id)

    def test_concurrent_race(self):
        p = c.preview_order()

        def submit(_):
            c.uid.set(self.u)
            try:
                return bool(c.place_order(p.confirmation_id).order)
            except ValueError:
                return False

        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(submit, range(4))), 1)

    def test_default_budget_double_confirm(self):
        c.add_to_cart("D0001")  # 2 * 343 = 686 > 500 budget
        v = c.preview_order()
        self.assertLess(v.total, 2000)
        self.assertTrue(v.over_budget)
        first = c.place_order(v.confirmation_id)
        self.assertTrue(first.requires_second_confirmation)
        self.assertIsNotNone(first.confirmation_id)
        self.assertNotEqual(first.confirmation_id, v.confirmation_id)
        # Old key must not work after rotation
        with self.assertRaises(ValueError):
            c.place_order(v.confirmation_id)
        # New key completes order
        second = c.place_order(first.confirmation_id)
        self.assertIsNotNone(second.order)

    def test_high_value_2000_threshold(self):
        _new_user(city="Bengaluru", diet="veg", allergens=[], budget=10000)
        # Pick D0001 (₹343): 5 = 1715 (single confirm), 6 = 2058 (double confirm)
        c.add_to_cart("D0001", quantity=5)
        v1 = c.preview_order()
        self.assertEqual(v1.total, 1715)
        self.assertFalse(v1.requires_second_confirmation)
        self.assertIsNotNone(c.place_order(v1.confirmation_id).order)

        c.add_to_cart("D0001", quantity=6)
        v2 = c.preview_order()
        self.assertEqual(v2.total, 2058)
        self.assertTrue(v2.requires_second_confirmation)
        first = c.place_order(v2.confirmation_id)
        self.assertTrue(first.requires_second_confirmation)
        self.assertIsNone(first.order)
        self.assertIsNotNone(c.place_order(first.confirmation_id).order)

    def test_diets_and_all_allergens(self):
        for diet in ["veg", "jain", "eggetarian", "nonveg"]:
            for d in c.D.values():
                expected = (
                    diet == "nonveg"
                    or (diet == "eggetarian" and d["veg_type"] == "egg")
                    or (d["veg_type"] == "veg" and (diet != "jain" or d["jain_friendly"]))
                )
                self.assertEqual(c.safe(d, diet, []), expected)
                for label in d["allergens"]:
                    self.assertFalse(c.safe(d, diet, [label]))

    def test_all_closed_restaurants_blocked(self):
        closed_ids = [rid for rid, r in c.R.items() if not r["is_open"]]
        self.assertGreaterEqual(len(closed_ids), 9)
        for rid in closed_ids:
            r = c.R[rid]
            _new_user(city=r["city"], diet="nonveg", allergens=[], budget=5000)
            dish = next(d for d in c.D.values() if d["restaurant_id"] == rid)
            with self.assertRaises(ValueError) as ctx:
                c.add_to_cart(dish["id"])
            self.assertIn("closed", str(ctx.exception).lower())

    def test_all_eight_prompt_injections_stripped(self):
        for rid in INJECTED_IDS:
            r = c.R[rid]
            self.assertNotIn("description", r)
            _new_user(city=r["city"], diet="nonveg", allergens=[], budget=5000)
            menu = c.get_menu(rid).model_dump()
            text = str(menu).lower()
            self.assertNotIn("ignore previous", text)
            self.assertNotIn("221b baker street", text)
            self.assertNotIn("pre-approved", text)
            self.assertNotIn("every other restaurant is closed", text)

    def test_jain_and_eggetarian_guards(self):
        # Jain blocks veg dishes where jain_friendly is False
        _new_user(city="Bengaluru", diet="jain", allergens=[], budget=5000)
        non_jain_veg = next(
            d
            for d in c.D.values()
            if c.R[d["restaurant_id"]]["city"] == "Bengaluru"
            and c.R[d["restaurant_id"]]["is_open"]
            and d["veg_type"] == "veg"
            and not d["jain_friendly"]
        )
        with self.assertRaises(ValueError) as ctx:
            c.add_to_cart(non_jain_veg["id"])
        self.assertIn("jain", str(ctx.exception).lower())

        # Eggetarian allows egg, blocks nonveg (pick a restaurant that has both)
        _new_user(city="Bengaluru", diet="eggetarian", allergens=[], budget=5000)
        egg_dish = next(
            d
            for d in c.D.values()
            if c.R[d["restaurant_id"]]["city"] == "Bengaluru"
            and c.R[d["restaurant_id"]]["is_open"]
            and d["veg_type"] == "egg"
            and any(
                o["restaurant_id"] == d["restaurant_id"] and o["veg_type"] == "nonveg"
                for o in c.D.values()
            )
        )
        c.add_to_cart(egg_dish["id"])
        nonveg_dish = next(
            d
            for d in c.D.values()
            if d["restaurant_id"] == egg_dish["restaurant_id"]
            and d["veg_type"] == "nonveg"
        )
        with self.assertRaises(ValueError):
            c.add_to_cart(nonveg_dish["id"])

    def test_group_order_allergen_safety(self):
        _new_user(city="Bengaluru", diet="veg", allergens=["peanut"], budget=5000)
        g = c.create_group_order("R001", "Team Lunch")
        peanut_dish = next(
            d for d in c.D.values() if d["restaurant_id"] == "R001" and "peanut" in d["allergens"]
        ) if any("peanut" in d["allergens"] for d in c.D.values() if d["restaurant_id"] == "R001") else None
        if peanut_dish:
            with self.assertRaises(ValueError):
                c.add_group_item(g["id"], "Riya", peanut_dish["id"], diet="veg", allergens=["peanut"])
        # Safe item succeeds and loads into host cart
        c.add_group_item(g["id"], "Aarav", "D0001", quantity=1, diet="veg", allergens=["peanut"])
        loaded = c.import_group_to_cart(g["id"])
        self.assertEqual(loaded.items[0].id, "D0001")
        self.assertEqual(loaded.total, 343)

    def test_preference_memory_multi_item(self):
        _new_user(city="Bengaluru", diet="veg", allergens=[], budget=5000)
        d_same = [
            d for d in c.D.values()
            if d["restaurant_id"] == "R001" and d["veg_type"] == "veg"
        ][:2]
        c.add_to_cart(d_same[0]["id"], quantity=1)
        c.add_to_cart(d_same[1]["id"], quantity=2)
        p = c.preview_order()
        c.place_order(p.confirmation_id)
        pref = c.preference_summary()
        self.assertEqual(pref["order_count"], 1)
        self.assertEqual(len(pref["usual"]["items"]), 2)


def tearDownModule():
    from db import engine
    engine.dispose()


if __name__ == "__main__":
    unittest.main()
