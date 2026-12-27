# 16 — Development Roadmap (Phases 1–10)

Prioritized to maximize mandatory competition requirements first while avoiding unnecessary rewrites.

| Phase | Objective | Est. Effort | Primary Impact |
|---|---|---:|---|
| **Phase 0** | Discovery, audits, baseline, target architecture *(this phase)* | Done | Risk visibility |
| **Phase 1** | Stabilization, config extraction, repo hygiene & regression tests | 0.5 day | Clean foundation |
| **Phase 2** | DB extensions (`conversations`, `order_events`, group tokens), Alembic & live Neon PG verification | 1 day | M1, M2, Auth |
| **Phase 3** | Commerce polish (structured errors, closed-menu flag, module split) | 0.5 day | M2 |
| **Phase 4** | Centralized guardrails & unified `constraints.py` (fixes **TG-001/002/003**) | 1 day | M5 (**CRITICAL**) |
| **Phase 5** | MCP server extraction & external client validation (Inspector / Cursor / Claude) | 0.5 day | M3 |
| **Phase 6** | Intelligent agent controller, durable conversation memory & mutation-safe fallback (fixes **TG-004/005**) | 1.5 days | M4 (**HIGH**) |
| **Phase 7** | Frontend polish, real token streaming (**TG-008**), chat persistence, a11y | 1 day | G1, G3, UX |
| **Phase 8** | Group auth fix (**TG-006**), host tab fix, live weather check, Hinglish & voice check | 1 day | G2, Bonus (+30) |
| **Phase 9** | Expanded multi-turn / hidden-test-style eval suite (**TG-007**) & live LLM benchmark | 0.5 day | M6 |
| **Phase 10** | Public GitHub repo, live HTTPS deploy (Neon PG), docs & demo prep (**TG-009**) | 0.5 day | Engineering & Submission |

---

## Phase 1 — Foundation, Stabilization & Regression Testing
- **Requirements:** Engineering hygiene, reproducible baseline.
- **Current:** Working app with minor clutter (`venv/`, `repopack-output.txt`, unused `PRICE_WORDS`, unused `SessionRow` import, unpinned `sqlalchemy`/`psycopg` ranges).
- **Retain:** All core files & dataset untouched.
- **Modify:** `.gitignore`, `.dockerignore`, `requirements.txt`, `start.bat`, `test_policy.py`.
- **New:** `config.py` (centralized typed settings), failing regression tests marked for TG-001–TG-006.
- **Acceptance Criteria:** Clean `.gitignore` (excludes `venv/`, `repopack-output.txt`), zero unused imports/dead code, `config.py` read across modules, baseline tests still pass.
- **Risks:** Low.

## Phase 2 — Auth, Database & User Isolation Completion
- **Requirements:** M1, M2.13, TG-004/TG-006 prerequisites.
- **Current:** Strong SQLite WAL + unverified PG path; missing `conversations`, `conversation_messages`, `agent_runs`, `order_events`, and `group_order_items.participant_token_hash`.
- **Retain:** `users`, `sessions`, `restaurants`, `dishes`, `cart_items`, `pending_confirmations`, `orders`, `group_orders`.
- **Modify:** `db.py`, `commerce.py` (remove import-time seeding side effect into FastAPI `lifespan`), `.github/workflows/test.yml` (add Postgres service job).
- **New:** Alembic migration setup (`alembic/`), `conversation.py` data models.
- **Test Cases:** All existing tests pass against **both** SQLite WAL **and** live PostgreSQL (Neon or Docker PG); expired session pruning; Alembic upgrade/downgrade.
- **Acceptance Criteria:** Both SQLite and PostgreSQL verified green; zero import-time DB mutations.
- **Risks:** Minor SQLAlchemy 2.1 vs PG dialect quirks (mitigated by testing live PG in CI).

## Phase 3 — Commerce API Completion & Transaction Correctness
- **Requirements:** M2.
- **Current:** Search/ETA/cart/order/lifecycle all verified; lacks structured error codes and explicit closed-kitchen menu metadata handling.
- **Retain:** Exact ETA formula, single-restaurant cart, `conflict_reason()` rules.
- **Modify:** `commerce.py` (slim down; return typed error codes alongside clear text messages; surface `open_warning` on closed `get_menu`).
- **Test Cases:** Closed menu read warning, structured error assertions, ETA consistency regression.
- **Acceptance Criteria:** Zero regressions in M2; clean error contract shared by REST, MCP, and agent.
- **Risks:** Low (keep REST/MCP message strings backwards compatible).

## Phase 4 — Centralized Guardrails & Confirmation Safety
- **Requirements:** M5 (**fixes TG-001, TG-002, TG-003**).
- **Current:** Saved profile & confirmation checks are strong; **newly stated** conversational budgets/allergies are skipped on edit / `add one more` turns.
- **New:** `constraints.py` (unified extractor + merger), `guardrails.py` (single policy validator including `unsupported_allergen` check).
- **Modify:** `commerce.py`, `agent.py` (call `constraints.py` + `guardrails.py` before every mutation branch).
- **Test Cases:** TG-001 (`"make it two under ₹100"` rejected), TG-002 (`"make it two without dairy"` refused/swapped), TG-003 (`"add one more under ₹100"` rejected), unsupported allergy in LLM mode, ₹2,000 vs ₹2,001 boundary.
- **Acceptance Criteria:** 100% pass on TG-001/002/003 and all M5 scenarios; 0 violations.
- **Risks:** Medium — ensure merged constraints clear properly when cart is cleared or order is placed.

## Phase 5 — MCP Contract Completion & External Client Validation
- **Requirements:** M3.
- **Current:** All 8 tools verified via Python MCP SDK; external UI clients unverified.
- **New:** `mcp_server.py` (thin FastMCP wrapper cleanly split from `commerce.py`).
- **Modify:** `main.py` (mount from `mcp_server.py`).
- **Test Cases:** Run MCP Inspector, Cursor, or Claude Desktop against `/mcp` with bearer token; record tool discovery & preview→confirm→place→track→cancel screenshots/logs.
- **Acceptance Criteria:** Exact 8 tool names & schemas unchanged; external client verified end-to-end.
- **Risks:** Low.

## Phase 6 — Intelligent Genie Agent, Conversation Memory & Reliable Execution
- **Requirements:** M4 (**fixes TG-004, TG-005**).
- **Current:** `_run_llm()` lacks conversation history & falls back unsafely after cart mutation; deterministic mode fails `"something cheaper"`.
- **New:** `agent_controller.py`, `conversation.py` (sliding history + active constraints + `mutated_cart` flag + `agent_runs` logging).
- **Modify:** `agent.py` (delegate to controller, pass `usual` dishes + active constraints + recent messages to LLM, reconcile instead of replaying mutation on failure, support `"something cheaper"` in deterministic mode).
- **Test Cases:** Multi-turn `"Order paneer"` → `"something cheaper"` → `"without dairy"` → `"make it two"` → `"yes"`; mocked LLM timeout after `add_to_cart` confirms qty stays `1`; live LLM smoke test (Gemini/Groq) with exact token/cost logging.
- **Acceptance Criteria:** TG-004 & TG-005 resolved; live LLM verified with cost telemetry.
- **Risks:** Medium — manage prompt length/cost with compact sliding window (last 8–10 turns).

## Phase 7 — Frontend Improvements, Real Streaming & Live Tracking
- **Requirements:** G1, G3 (**fixes TG-008**).
- **Current:** Good visual design, trace pills, 5-stage stepper; simulated burst streaming, chat lost on reload, no thinking indicator, `group.html` missing cache buster.
- **Modify:** `agent_controller.py` (real `stream: true` SSE token proxy for LLM mode), `static/app.js`, `static/index.html`, `static/style.css`, `static/group.html`.
- **Test Cases:** Verify incremental TTFB delta gaps in LLM streaming; Desktop (1440px), Tablet (768px), Mobile (390px) checks; dialog focus/escape & profile-edit cart-reset warning; SSE backoff.
- **Acceptance Criteria:** True token streaming in LLM mode; chat rehydration on reload; clean responsive layouts.
- **Risks:** Low.

## Phase 8 — Preference Memory, Hinglish, Voice, Group Orders & Weather
- **Requirements:** G2, Bonus (+30) (**fixes TG-006**).
- **Current:** Group DELETE is unauthenticated; host loses `sessionStorage` token in new tab; live weather & voice hardware untested.
- **Modify:** `commerce.py`, `main.py`, `static/group.js`, `static/group.html`, `weather.py` (log errors), `agent_controller.py` (richer Hinglish + usual dishes in prompt).
- **Test Cases:** Stranger `DELETE /api/group/{id}/items/{item_id}` returns `401/403`; participant with valid token can remove own item; host can remove any item & load cart cleanly from new tab; live Open-Meteo check; browser mic/TTS manual check.
- **Acceptance Criteria:** TG-006 closed; all bonus features verified live.
- **Risks:** Low–Medium.

## Phase 9 — Comprehensive Evaluation & Hidden-Test Simulation
- **Requirements:** M6 (**fixes TG-007**).
- **Current:** Official 40 + extended 10 are single-turn only.
- **New:** `evals_multiturn.json` (TG-001–TG-005, swaps, mid-turn allergy/budget changes, prompt injections in chat, Hinglish, group auth).
- **Modify:** `evaluate.py` (support multi-turn conversations, P95 latency, real LLM token/cost accounting, remove brittle hardcoded text checks).
- **Test Cases:** Run official 40, extended 10, and multi-turn suite in both deterministic AND live LLM modes.
- **Acceptance Criteria:** `0` constraint violations across all suites in both modes; honest metrics documented in `README.md`.
- **Risks:** Low (keep official 40 rows unmodified).

## Phase 10 — Deployment, Documentation, Demo & Submission
- **Requirements:** Engineering, **TG-009**, public repo + live HTTPS.
- **Modify:** `Dockerfile` (support `$PORT` + `HEALTHCHECK`), `README.md` (live URL, repo URL, updated eval tables, MCP Inspector proof), `ARCHITECTURE.md`.
- **Tasks:** Remove `venv/` & `repopack-output.txt` before committing; `git init` → push to new **public** GitHub repo; configure Neon PostgreSQL + optional LLM key on Render/Railway/Fly.io; probe public `/health` & `/mcp` with fresh `/api/eval/token`; rehearse 3 walkthrough answers.
- **Acceptance Criteria:** CI green (SQLite + PG), public GitHub repo live, HTTPS `/mcp` verified with external client, bonus features working live.
- **Risks:** Free-tier cold starts (mitigate with warm-up ping before demo/judging).
