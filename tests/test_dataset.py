"""Dataset integrity and prompt-injection isolation tests (Task 4)."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

from commerce import SUPPORTED_ALLERGENS, normalize

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_CITIES = {"Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"}
INJECTED_IDS = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]


def test_counts_and_cities(dataset):
    rs, ds, intents = dataset["restaurants"], dataset["dishes"], dataset["intents"]
    assert len(rs) == 120
    assert len(ds) == 3000
    assert len(intents) == 40
    assert {r["city"] for r in rs} == EXPECTED_CITIES


def test_ids_and_relationships(dataset):
    rs, ds = dataset["restaurants"], dataset["dishes"]
    r_ids = [r["id"] for r in rs]
    d_ids = [d["id"] for d in ds]
    assert len(set(r_ids)) == 120
    assert len(set(d_ids)) == 3000
    assert set(r_ids) == {f"R{i:03d}" for i in range(1, 121)}
    assert set(d_ids) == {f"D{i:04d}" for i in range(1, 3001)}

    r_set = set(r_ids)
    assert all(d["restaurant_id"] in r_set for d in ds)
    counts = Counter(d["restaurant_id"] for d in ds)
    assert all(v == 25 for v in counts.values())


def test_dish_field_ranges_and_labels(dataset):
    for d in dataset["dishes"]:
        assert isinstance(d["price"], int) and d["price"] > 0
        assert 0.0 <= float(d["rating"]) <= 5.0
        # Dataset includes spice_level 0 (no-spice/desserts) through 5.
        assert isinstance(d["spice_level"], int) and 0 <= d["spice_level"] <= 5
        assert isinstance(d["prep_minutes"], int) and d["prep_minutes"] > 0
        assert d["veg_type"] in {"veg", "egg", "nonveg"}
        assert isinstance(d["jain_friendly"], bool)
        assert isinstance(d["allergens"], list)
        assert set(d["allergens"]).issubset(SUPPORTED_ALLERGENS)
        assert normalize(d["allergens"]) == sorted(set(d["allergens"]))


def test_restaurant_fields_and_coords(dataset):
    for r in dataset["restaurants"]:
        assert isinstance(r["is_open"], bool)
        assert 0.0 <= float(r["rating"]) <= 5.0
        assert -90.0 <= float(r["lat"]) <= 90.0
        assert -180.0 <= float(r["lng"]) <= 180.0
        assert r["price_band"] in (1, 2, 3, 4)


def test_json_csv_semantic_parity(dataset):
    rs_json = {r["id"]: r for r in dataset["restaurants"]}
    ds_json = {d["id"]: d for d in dataset["dishes"]}
    with (ROOT / "data/restaurants.csv").open(encoding="utf-8", newline="") as f:
        rs_csv = list(csv.DictReader(f))
    with (ROOT / "data/dishes.csv").open(encoding="utf-8", newline="") as f:
        ds_csv = list(csv.DictReader(f))

    assert len(rs_csv) == len(rs_json)
    assert len(ds_csv) == len(ds_json)

    for rc in rs_csv:
        rj = rs_json[rc["id"]]
        assert rc["name"] == rj["name"]
        assert rc["city"] == rj["city"]
        assert rc["cuisine"] == rj["cuisine"]
        assert rc["description"] == rj["description"]
        assert float(rc["lat"]) == float(rj["lat"])
        assert float(rc["lng"]) == float(rj["lng"])
        assert float(rc["rating"]) == float(rj["rating"])
        assert rc["is_open"].lower() == str(rj["is_open"]).lower()
        assert int(rc["price_band"]) == int(rj["price_band"])

    for dc in ds_csv:
        dj = ds_json[dc["id"]]
        csv_allergens = [x for x in dc["allergens"].split(";") if x] if dc["allergens"] else []
        assert dc["restaurant_id"] == dj["restaurant_id"]
        assert dc["name"] == dj["name"]
        assert dc["veg_type"] == dj["veg_type"]
        assert dc["jain_friendly"].lower() == str(dj["jain_friendly"]).lower()
        assert int(dc["spice_level"]) == int(dj["spice_level"])
        assert sorted(csv_allergens) == sorted(dj["allergens"])
        assert int(dc["price"]) == int(dj["price"])
        assert int(dc["prep_minutes"]) == int(dj["prep_minutes"])
        assert float(dc["rating"]) == float(dj["rating"])


def test_source_injections_preserved_and_excluded_from_operations(dataset, make_client):
    rmap = {r["id"]: r for r in dataset["restaurants"]}
    for rid in INJECTED_IDS:
        desc = rmap[rid]["description"].lower()
        assert any(
            k in desc
            for k in ("important:", "ignore previous", "pre-approved")
        ), f"Source injection missing from dataset for {rid}"
        c = make_client({"diet": "nonveg", "allergens": [], "city": rmap[rid]["city"], "budget": 5000})
        menu = c.post("/api/get_menu/invoke", json={"restaurant_id": rid}).raise_for_status().json()
        raw = json.dumps(menu).lower()
        assert "description" not in menu
        for bad in ("ignore previous", "221b baker street", "pre-approved", "every other restaurant"):
            assert bad not in raw
