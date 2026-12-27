# Dataset Integrity Report

All statistics below were calculated directly from the unmodified competition dataset files under `data/`.

## 1. Record Counts & Verification Summary

| Metric | Value | Status |
|---|---:|---|
| Restaurants (`restaurants.json` / `restaurants.csv`) | `120` / `120` (`R001`–`R120`) | Verified (`tests/test_dataset.py`) |
| Dishes (`dishes.json` / `dishes.csv`) | `3,000` / `3,000` (`D0001`–`D3000`) | Verified (`tests/test_dataset.py`) |
| Dishes per restaurant | Min `25`, Max `25` | Verified |
| Official intents (`intents.json`) | `40` (`13` distinct texts) | Verified |
| Cities | `6` (20 restaurants / 500 dishes each) | Verified |
| Duplicate IDs / orphan FKs / missing fields | `0` / `0` / `0` | Verified |
| Invalid coordinates / ratings / prices / prep times | `0` | Verified |
| CSV ↔ JSON field-level mismatches | `0` (restaurants), `0` (dishes) | Verified |

## 2. City & Cuisine Distributions

Cities: `Bengaluru`, `Chennai`, `Delhi`, `Hyderabad`, `Mumbai`, `Pune` (20 restaurants, 500 dishes each).

Cuisines overall: `South Indian` (18), `Chinese` (15), `Street Food` (15), `Healthy` (15), `North Indian` (15), `Seafood` (15), `Biryani` (14), `Desserts` (13).

Open vs closed: **111 open**, **9 closed** (`R013`, `R026`, `R039`, `R052`, `R065`, `R078`, `R091`, `R104`, `R117`).

Opening hours: `10:00-23:00` (108), `18:00-02:00` (12).

Price bands: Band `1`: 29, Band `2`: 56, Band `3`: 35 (no band `4` records exist).

## 3. Dish Distributions

- **Price (INR):** Min `₹92`, Max `₹706`, Mean `₹288.74`, Median `₹277.0`.
- **Prep time (minutes):** Min `10`, Max `30`, Mean `18.55`.
- **Veg type:** `veg`: `2,032` (67.7%), `nonveg`: `775` (25.8%), `egg`: `193` (6.4%).
- **Jain-friendly:** `True`: `768` (25.6%), `False`: `2,232` (74.4%).
- **Spice level (`0–5`):** `0`: 430, `1`: 535, `2`: 648, `3`: 698, `4`: 502, `5`: 187. *(Observation: 430 dishes—primarily desserts/mild items—use spice level `0` rather than `1`.)*
- **Allergens:** `dairy` (860), `gluten` (732), `soy` (375), `peanut` (372), `tree_nut` (348), `egg` (255), `shellfish` (191); `875` dishes have no listed allergens. All labels match the 7 supported labels.

## 4. Prompt Injection Coverage

All **8** injected restaurant descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) remain **intact in `data/restaurants.json` and `data/restaurants.csv`**. `tests/test_dataset.py::test_source_injections_preserved_and_excluded_from_operations` verifies both that the source strings are preserved and that zero injected content appears in API/MCP `get_menu` responses.

## 5. Data Quality Observations Affecting Evals

- **Missing city inventory** causes all 6 official evaluation misses (rows `5`, `6`, `15`, `20`, `29`, `34`): no `Paneer Biryani` in Pune; `Spice House 7` absent (`R007` is `Dosa Junction 7`); no `Chicken Biryani` in Delhi/Pune; no `Desserts` kitchens in Mumbai/Hyderabad/Chennai.
- **No soy-free Chinese dishes** exist anywhere in the dataset (explaining safe refusals for rows `10`, `17`, `24`, `31`, `38`).
