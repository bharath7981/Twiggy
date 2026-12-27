# Twiggy Genie architecture

One FastAPI Python process serves the commerce API, the remote FastMCP server (`/mcp`), the hybrid Genie web agent, the SSE live-tracking stream, and the responsive web UI (including shared-link group ordering). All layers share the **exact same typed commerce & guardrails service**.

```mermaid
flowchart TD
  B["Browser UI (Chat, Live Cart, Stepper, History)"] -->|Bearer + SSE| API["FastAPI Gateway & Auth"]
  G_UI["Friends (/group/:id)"] -->|Public group link| API
  API --> AG["Hybrid Genie Agent (LLM or Deterministic Fallback)"]
  AG -->|Streamable HTTP SDK /mcp| M["FastMCP Server (/mcp)"]
  EXT["External MCP Client (Cursor / Inspector / Judges)"] -->|Bearer| M
  M --> H["Typed Commerce & Guardrails Service"]
  API --> H
  H --> REPO["SQLAlchemy 2.0 Repository Layer"]
  REPO -->|"DATABASE_URL (Prod)"| PG[("PostgreSQL (Neon / Supabase)")]
  REPO -->|"Local / CI fallback"| SL[("SQLite (WAL mode)")]
  API --> WX["Time-of-day & Weather (Open-Meteo, cached)"]
```

## Database choice: PostgreSQL (Neon) + SQLite WAL fallback

- **Production (free & efficient):** **PostgreSQL on Neon** (`DATABASE_URL=postgresql://...`). Serverless free tier with persistent storage across container redeploys, true concurrent reads/writes, and row-level locking (`SELECT ... FOR UPDATE`) for race-safe order confirmation.
- **Local dev & CI (zero config):** **SQLite in WAL mode** (`PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000`). Reads (`read_session`) never take write locks; writes (`write_session`) use `BEGIN IMMEDIATE` for atomic checkout.
- **Normalized schema** (`db.py`): `users`, `sessions`, `restaurants`, `dishes`, `cart_items`, `pending_confirmations`, `orders`, `group_orders`, `group_order_items`. Seeded idempotently from `data/*.json` preserving `R001`–`R120` and `D0001`–`D3000`.

## Trust boundaries & guardrails

- **Authentication:** Salted `scrypt` password hashes; 24-hour session tokens stored only as SHA-256 digests. Every protected HTTP route, SSE tick, and MCP call requires `Authorization: Bearer <token>`. SSE `/api/events` revalidates the session on every loop tick and closes immediately upon logout/expiry.
- **Prompt injection defense:** All 8 injected restaurant descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) live in `restaurants.raw_description` solely for auditability and are **never** loaded into `R`, returned by any tool, or sent to any LLM prompt.
- **Hard guardrails in code:** Diet (`veg`, `jain`, `eggetarian`, `nonveg`), allergen exclusions (all 7 labels), city check, `is_open` check, single-restaurant cart, `max_total`, quantity limits, and confirmation checks all run inside transactional handlers in `commerce.py` (never solely in prompts).
- **Hybrid LLM safety gate:** When `LLM_API_KEY` is configured (Gemini / Groq / OpenRouter), Genie uses OpenAI-compatible tool-calling **exclusively through the authenticated `/mcp` Streamable HTTP client**. A hard code gate inside `agent.py` blocks `place_order` unless the current user message is an explicit affirmative confirmation carrying a valid `confirmation_id` from the preceding preview. If no API key is set or the LLM errors, it cleanly falls back to the upgraded deterministic planner.
- **ETA & simulation:** `eta_minutes = prep_minutes + ceil(km * 3)` (equirectangular distance at 20 km/h from user lat/lng or city centre). Order status is derived from elapsed time (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, step length `STEP_SECONDS`, default 20s). Only `PLACED` and `ACCEPTED` can be cancelled.
- **Group orders:** Friends join via `/group/<id>`, declare their own diet & allergens (validated on add), and pick dishes from the shared restaurant. When the host imports the group into their cart, host profile guardrails apply and checkout goes through the standard `preview_order` → `place_order` flow (including double confirmation above budget / ₹2,000).

## Walkthrough answers

**1. Why does the confirmation ID live in code?**
A compromised client, LLM hallucination, or prompt injection could bypass prompt-only instructions and call `place_order` directly. `preview_order` stores a cryptographically random, 5-minute expiring token bound to the exact JSON snapshot of the user's cart inside a locked DB transaction (`SELECT ... FOR UPDATE` on PostgreSQL / `BEGIN IMMEDIATE` on SQLite). Every cart mutation invalidates it. Concurrent replays cannot both win. Orders exceeding the user's budget or ₹2,000 rotate to a **brand new** token on the first `place_order` call, requiring a second explicit `yes`.

**2. How does the agent decide to ask vs act?**
Genie asks **one** clarifying question when required context is missing (vague request like `"something nice"`, empty cart on `"make it two"`, ambiguous cart line, missing restaurant, or greeting). When constraints are clear, it acts up to `preview_order` and stops for human confirmation—it never places an order without explicit consent. For unavailable dishes, it either refuses with the exact conflict reason (allergen/diet/closed kitchen) or offers an alternative before adding anything.

**3. One eval failure and what changed**
Row 5 requests `"order 10 paneer biryanis for the office"` in Pune (no Pune restaurant serves Paneer Biryani). The initial planner asked whether to suggest a substitute dish, but dropped that proposed search context when the user answered `"yes"`. We persist `alternative_text` on the user record so answering `"yes"` proceeds to a **preview** of the alternative (never directly placing the order), and high-value orders (> ₹2,000) still enforce two fresh confirmations. We also fixed a false-positive allergen regex where harmless phrases like `"no problem, give me a dosa"` triggered an unsupported-allergen refusal, and updated `agent.py` to support `"add one more"`, `"₹300 budget"`, and `"sweet"` → `Desserts`.

## Production hardening status

- **Implemented and verified:** Centralized `config.py`, SQLite WAL + PostgreSQL SQLAlchemy layer with Alembic migrations (`0001_phase2_schema`, `0002_phase6_conversations`, `0003_phase8_bonus`), persistent conversations & execution tracking, `genie/` package (intents, dish normalization index, references, clarification resumption, grounded ranking, Hinglish normalization, honest cost tracking), `constraints.py` + `guardrails.py`, hardened FastMCP `/mcp` (`ToolAnnotations`, `TransportSecuritySettings`, `currency="INR"`, `limit`/`offset`), collaborative group ordering with SHA-256 `group_participants` auth (**`TG-006` resolved**), SSE `/api/group/{id}/events`, favourites CRUD (`/api/favourites`), voice `en-IN`/`hi-IN` controls, `Asia/Kolkata` + cached Open-Meteo weather (`time_only` fallback), `mcp_judge.py` (`15/15`, `41/41` schemas valid), `run_agent_multiturn.py` (`15/15`), `run_bonus_evaluation.py` (`25/25`), and **342 passed / 1 skipped [PG]** pytest tests locally (343 total including PostgreSQL CI/disposable-DB run).
- **Known limitations / pending external checks:**
  - Real incremental LLM SSE token streaming (`TG-008` — P3 polish; current mode emits words in a burst after response completion).
  - Live external verification against Neon PostgreSQL, a live LLM API key, physical microphone input, Open-Meteo live weather calls, and Cursor/Claude/MCP Inspector interactive UI.
  - Public HTTPS deployment with `PUBLIC_ORIGIN` configured and dynamic `$PORT` support.
  - Keep `LLM_API_KEY` and `DATABASE_URL` strictly in environment secrets (never committed to Git).
