# Phase 1 Technical Audit

*Built on the verified Phase 0 discovery (archived outside repository) and updated with Phase 1 stabilization changes.*

## 1. Existing Architecture Summary

Single-process FastAPI application combining:
1. **Commerce & Guardrails API (`commerce.py`, `db.py`)** — SQLAlchemy 2.0 relational layer (PostgreSQL via `DATABASE_URL`, SQLite WAL fallback via `DB`), seeded idempotently from `data/*.json` (120 restaurants, 3,000 dishes).
2. **Remote MCP Server (`commerce.py` → `/mcp`)** — Official Python SDK `FastMCP`, stateless Streamable HTTP, bearer auth, exact 8 typed tools.
3. **Hybrid Genie Agent (`agent.py`)** — Optional OpenAI-compatible LLM tool loop over `/mcp` with hard `place_order` code gate + deterministic fallback planner.
4. **Web UI & Bonuses (`static/*`, `weather.py`)** — Vanilla HTML/CSS/JS, SSE streaming & live tracking, collapsible trace pills, group ordering (`/group/<id>`), IST + Open-Meteo suggestions, Hinglish & Web Speech API.
5. **Centralized Config (`config.py`)** — Added in Phase 1 using `pydantic-settings` (backward-compatible env names, zero secret exposure in repr/summary/health).

## 2. Requirement Satisfaction Summary

- **Verified locally (SQLite WAL, deterministic mode):** M1 (auth, profile, isolation, eval token, SSE revocation), M2 (search, filters, ETA, closed blocking, 5-stage lifecycle, cancel), M3 (Streamable HTTP `/mcp`, 8/8 typed tools, confirmation checks via official SDK), M6 (40 official + 10 extended reproducible evals), G2 (`"my usual"` / order history), G3 (live SSE stepper).
- **Partial / Known Defects:** M4 & M5 (**TG-001, TG-002, TG-003, TG-004, TG-005**), G1 (**TG-008** burst streaming), Bonus B3 (**TG-006** group DELETE auth + host `sessionStorage` tab loss).
- **Unverified / Pending External Setup:** Live PostgreSQL execution, live LLM API key mode, external MCP client UI (Cursor / Claude Desktop / Inspector), live Open-Meteo call, browser voice hardware check, public GitHub repo, live HTTPS deployment.

## 3. Confirmed Defects (Covered by Strict `xfail` Tests in Phase 1)

| ID | Priority | Summary | Test Marker |
|---|---|---|---|
| **TG-002** | **P0** | New allergy (`without dairy`) ignored on quantity edit | `tests/test_multiturn.py::test_02_quantity_edit_respects_new_dairy_allergy` |
| **TG-001** | **P1** | New budget (`under ₹100`) ignored on quantity edit | `tests/test_multiturn.py::test_01_quantity_edit_respects_new_budget` |
| **TG-003** | **P1** | New budget (`under ₹100`) ignored on `"Add one more"` | `tests/test_multiturn.py::test_03_add_one_more_respects_new_budget` |
| **TG-004** | **P1** | Incomplete LLM conversation history & `"yes, but make it two"` / `"something cheaper"` | `tests/test_multiturn.py::test_16_yes_but_make_it_two` |
| **TG-005** | **P1** | Fallback `plan()` doubles cart after mid-turn LLM timeout | `tests/test_multiturn.py::test_24_and_25_llm_failure_after_mutation_must_not_duplicate` |
| **TG-006** | **P2** | Unauthenticated `DELETE /api/group/{id}/items/{item_id}` succeeds (`200`) | `tests/test_group_orders.py::test_participant_cannot_remove_another_participants_item` |
| **TG-007** | **P2** | Original eval scripts are single-turn only | Tracked for Phase 9 |
| **TG-008** | **P3** | Streaming emits completed reply in ~0.8 ms burst | Tracked for Phase 7 |

## 4. Suspected / Unverified Risks

- **P1:** Live PostgreSQL (`psycopg 3.3.10` + `SELECT ... FOR UPDATE`) untested until CI Postgres job or Neon DB URL runs.
- **P1:** Live LLM API behavior (Gemini/Groq/OpenRouter) untested without `LLM_API_KEY`.
- **P2:** In-memory rate limiter (`_rate_buckets`) and weather cache (`_cache`) do not share state across multiple worker replicas.
- **P2:** `commerce.py` (822 lines) and `agent.py` (~794 lines) remain oversized and tightly coupled (scheduled for split in Phases 3–6).
- **P2:** Group host opening `/group/{id}` in a new tab loses `sessionStorage.token` (scheduled for Phase 7/8).

## 5. Development Priorities & Affected Modules

1. **Phase 2 (DB & Auth):** `db.py`, Alembic migrations, `conversations` tables, `group_order_items.participant_token_hash`, live PostgreSQL verification.
2. **Phase 3 (Commerce):** Slim `commerce.py`, structured error codes, closed-menu metadata flag.
3. **Phase 4 (Guardrails — P0/P1):** `constraints.py` + `guardrails.py` (**fixes TG-001, TG-002, TG-003**).
4. **Phase 5 (MCP):** Extract `mcp_server.py`, verify in MCP Inspector / Cursor / Claude Desktop.
5. **Phase 6 (Agent — P1):** `agent_controller.py` + `conversation.py` (**fixes TG-004, TG-005**), live LLM smoke test.
6. **Phase 7 (Frontend):** Real LLM SSE streaming (**TG-008**), chat persistence, a11y, responsive polish.
7. **Phase 8 (Bonuses):** Group DELETE auth (**TG-006**), host tab continuity, live weather & voice checks.
8. **Phase 9 (Evals):** Multi-turn eval suite (**TG-007**) & live LLM benchmark.
9. **Phase 10 (Deploy):** Public GitHub repo, Neon PG + HTTPS deploy (`$PORT` + `HEALTHCHECK`), docs (**TG-009**).
