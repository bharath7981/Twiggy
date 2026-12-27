# Phase 9 Final Evaluation Report — Twiggy Genie

- **Environment:** Windows 11 (PowerShell 5.1), Python `3.11.9`, `.venv`, `mcp==1.29.0`
- **Database tested:** `sqlite-wal` (isolated temp DBs); PostgreSQL `test_postgres.py` **SKIPPED** (no live `DATABASE_URL`)
- **Interactive Dashboard:** [`evaluation_dashboard.html`](evaluation_dashboard.html) · **CSV:** [`evaluation_summary.csv`](evaluation_summary.csv)

## 1. Suite Results (Deterministic Mode)
| Suite | Total | Passed | Failed | Violations | Avg Calls | Avg (ms) | P95 (ms) | Cost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Official (`data/intents.json`) | 40 | **34** *(34/34 feasible)* | 6 *(dataset absences)* | **0** | 2.98 | 1,127.3 | 1,783.1 | \$0.00 |
| Extended (`evals_extended.json`) | 10 | **10** | 0 | **0** | 3.50 | 1,242.9 | 1,668.9 | \$0.00 |
| Multi-turn (`run_agent_multiturn.py`) | 15 | **15** | 0 | **0** | — | — | — | \$0.00 |
| MCP Judge (`evaluations/mcp_judge.py`) | 15 | **15** | 0 | **0** | — | — | — | \$0.00 *(41/41 schemas valid)* |
| Bonus (`run_bonus_evaluation.py`) | 25 | **25** | 0 | **0** | — | — | — | \$0.00 |
| `checks.py` (`CHECK_LIFECYCLE=1`) | 8 groups | **8** | 0 | **0** | — | — | — | \$0.00 |

## 2. Independent Dataset Feasibility (6 Official Misses)
- **ID 5** (Pune, `veg`): `dataset_inventory_unavailable` — no open Pune restaurant serves `Paneer Biryani`.
- **ID 6** (Bengaluru, `nonveg`): `requested_restaurant_absent` — `Spice House 7` does not exist in `data/restaurants.json`.
- **ID 15** (Delhi, `nonveg`): `dataset_inventory_unavailable` — no open Delhi restaurant serves `Chicken Biryani`.
- **ID 20** (Mumbai, `veg`, `tree_nut`): `dataset_inventory_unavailable` — no open Desserts kitchen in Mumbai has a tree-nut-free dish `<= ₹150`.
- **ID 29** (Pune, `nonveg`): `dataset_inventory_unavailable` — no open Pune restaurant serves `Chicken Biryani`.
- **ID 34** (Hyderabad, `veg`, `tree_nut`): `dataset_inventory_unavailable` — no open Desserts kitchen in Hyderabad has a tree-nut-free dish `<= ₹150`.

## 3. Defect Resolution
- **`TG-001`–`TG-007`: ALL RESOLVED.**
- **`TG-008`** (P3): Simulated word-by-word SSE burst (real provider token streaming remains open polish).
- **Phase 9 Status:** `COMPLETED` — **Phase 10 Readiness:** `READY WITH DOCUMENTED LIMITATIONS` (external checks pending: Neon PG, public HTTPS deploy, GitHub repo, Inspector/Cursor UI, physical mic, Playwright screenshots, live Open-Meteo).
