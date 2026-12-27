# Twiggy Genie

AI-ready food ordering platform across 6 Indian cities (`120` restaurants, `3,000` dishes, `40` official evaluation intents) with three coordinated layers:

1. **Twiggy Commerce API** (`FastAPI` + `SQLAlchemy 2.0` — PostgreSQL for production, SQLite WAL locally)
2. **Twiggy Remote MCP Server** (`/mcp` — official Python MCP SDK, stateless Streamable HTTP, bearer auth)
3. **Genie AI Web Application** (`static/` — streaming chat, collapsible tool traces, live cart, 5-stage order stepper, group orders, time/weather suggestions, Hinglish & voice UI)

**Local submission build.** See [Windows startup and walkthrough](START_HERE.md) and [current evaluation results](reports/submission/). Orders and payments are simulated. Each chat response displays a collapsible MCP trace by default. The expanded developer view is optional.

---

## Tech Stack

- **Backend:** Python 3.12 (verified on 3.11.9), FastAPI, Uvicorn, Pydantic v2, Pydantic Settings, SQLAlchemy 2.0, HTTPX
- **Database:** PostgreSQL (`psycopg` 3 — recommended free serverless host: [Neon](https://neon.tech)) in production; SQLite WAL fallback locally
- **MCP:** Official Python MCP SDK (`mcp==1.29.0`), Streamable HTTP at `/mcp`
- **AI Agent:** Hybrid OpenAI-compatible LLM tool loop (`gemini` / `groq` / `openrouter`) with hard `place_order` code gate + deterministic fallback planner (`$0.00`)
- **Frontend:** Vanilla HTML/CSS/JS, Server-Sent Events, Web Speech API
- **Ops & QA:** Docker, GitHub Actions (SQLite + PostgreSQL CI jobs), `pytest`, `pytest-asyncio`

---

## Quick Start

### Windows (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```
Or double-click **`start.bat`** (creates `.venv`, installs deps only when missing, runs on `PORT`, default `8000`).

### Linux / macOS
```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**. Health check: **http://127.0.0.1:8000/health**.

---

## Configuration (`.env.example`)

Copy `.env.example` to `.env` (never commit real secrets). Key variables:
- `DATABASE_URL=` — set to a PostgreSQL URL (e.g. Neon `postgresql://...`) for production; leave empty for SQLite (`DB=twiggy.db`).
- `LLM_PROVIDER=gemini` / `LLM_API_KEY=` — leave blank for zero-cost deterministic mode; set for `gemini`, `groq`, or `openrouter`.
- `MCP_URL=http://127.0.0.1:8000/mcp`
- `PUBLIC_ORIGIN=http://127.0.0.1:8000`
- `STEP_SECONDS=20`, `WEATHER_ENABLED=1`, `RATE_LIMIT_PER_MIN=120`

See [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) and [`docs/DATABASE.md`](docs/DATABASE.md) for details.

---

## Evaluation Token & MCP Connection

```sh
curl -sS http://127.0.0.1:8000/api/eval/token -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Hyderabad","budget":500}'
```

Each call creates a fresh isolated user and returns `{"token": "..."}` (valid 24 hours).

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": { "Authorization": "Bearer REPLACE_ME" }
    }
  }
}
```

Required 8 MCP tools (all typed input & output schemas): `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`. Full specification: [`docs/MCP_CONTRACT.md`](docs/MCP_CONTRACT.md).

---

## Tests & Evaluations

Run the server against a disposable database in deterministic mode. For a fast simulator set STEP_SECONDS=2 and disable live weather with WEATHER_ENABLED=0. For bulk local tests set RATE_LIMIT_PER_MIN=5000. Run the following commands in a separate terminal from the project root. The integration checks and evaluation scripts create test accounts and simulated orders.

~~~powershell
python test_policy.py
python -m pytest tests -q --tb=short
$env:CHECK_LIFECYCLE="1"
python checks.py
python evaluate.py --suite official --out reports/submission/official.json
python evaluate.py --suite extended --out reports/submission/extended.json
python evaluate.py --suite multiturn --out reports/submission/multiturn.json
python evaluate.py --suite mcp --out reports/submission/mcp.json
python evaluate.py --suite bonus --out reports/submission/bonus.json
~~~

For Bash, replace the PowerShell environment variable assignment with `export CHECK_LIFECYCLE=1`. The PostgreSQL test requires a disposable PostgreSQL DATABASE_URL and runs migrations. It skips on a SQLite-only setup.

### Current local results

| Suite | Passed | Reported violations | Mean calls | Mean latency | P95 | Model cost |
|---|---:|---:|---:|---:|---:|---:|
| [Official](reports/submission/official.json) | 34/40 | 0 | 2.98 | 793.9 ms | 1765.6 ms | $0 |
| [Extended](reports/submission/extended.json) | 10/10 | 0 | 3.5 | 1234.7 ms | 1788.9 ms | $0 |

The official score is **85%** across 40 rows with 13 distinct input texts. Cases 5, 6, 15, 20, 29 and 34 have no matching available catalogue option for the requested restaurant, dish or price under those profiles. The evaluator counts these as misses. See [dataset notes](docs/DATASET_REPORT.md). The source dataset and grading scripts are unchanged.

- **343 pytest cases passed** across four isolated test batches (342 cases) and a separate temporary PostgreSQL migration, seeding and isolation test. A Pydantic Settings annotation warning appeared in the local environment.
- **8/8 integration groups** and **10/10 policy tests** passed. [Integration output](reports/submission/integration.txt)
- [Local MCP judge](reports/submission/mcp_judge_results.json) passed **15/15** scenarios and **41/41** schema validations.
- [Multi-turn](reports/submission/multiturn.json) passed **15/15**. [Bonus](reports/submission/bonus_results.json) passed **25/25**, including simulated voice transcripts and time-only weather fallback.
- [Browser verification](reports/submission/verification.json) covered demo login, preview and trace controls at 1366px and 390px, plus desktop cancellation by follow-up button.

Runs used Python 3.12, local SQLite and deterministic routing. Some suites ran concurrently. Timing includes chat and confirmation turns and varies by machine. The reported cost covers model calls only. Hidden judge tasks, public deployment, live LLM, microphone and external weather service were outside this run. Older phase reports are historical snapshots.

### Cancellation safeguards

Genie validates dish words against the signed-in user's recent orders. An unknown dish, a conditional request or an ambiguous target cannot silently select an unrelated order. Eligibility and partial cancellation prompts bind a reply to the original whole order in the same conversation. A direct affirmative follow-up expires in 120 seconds. Genie rechecks live status over MCP and the backend enforces the cancellation window at mutation time. Only PLACED and ACCEPTED orders are eligible.

## Documentation & Roadmap

- [`docs/PHASE_1_AUDIT.md`](docs/PHASE_1_AUDIT.md) — Phase 1 audit & priorities
- [`docs/DATASET_REPORT.md`](docs/DATASET_REPORT.md) — Dataset counts, distributions & prompt injections
- [`docs/DATABASE.md`](docs/DATABASE.md) — Schema, locking, seeding & PG/SQLite setup
- [`docs/MCP_CONTRACT.md`](docs/MCP_CONTRACT.md) — MCP endpoint, auth & 8-tool contract
- [`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md) — Tracked defects (`TG-001`–`TG-008`)
- [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) — Setup & testing instructions
- [`ARCHITECTURE.md`](ARCHITECTURE.md) — System architecture & walkthrough notes
- [`docs/phase-0/16_DEVELOPMENT_ROADMAP.md`](docs/phase-0/16_DEVELOPMENT_ROADMAP.md) — Phases 1–10 plan
