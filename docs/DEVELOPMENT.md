# Development Guide (Windows & Linux)

## 1. Prerequisites

- Python `3.12` (recommended; verified working on `3.11.9`)
- Internet access for initial dependency install
- Optional: Docker (for PostgreSQL tests or container builds)

## 2. Setup

### Windows (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Or double-click **`start.bat`** (automatically creates `.venv`, installs dependencies only when missing, and starts on `PORT`, default `8000`). If port `8000` is occupied:
```powershell
set PORT=8001 && start.bat
```

### Linux / macOS
```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
```

## 3. Running Locally

```sh
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Health check (non-sensitive status, DB backend, counts, agent mode):
```sh
curl http://127.0.0.1:8000/health
```

## 4. Environment Configuration

Copy `.env.example` to `.env` (never commit `.env`).
- Leave `DATABASE_URL` blank for local SQLite (`twiggy.db`, WAL mode).
- Set `DATABASE_URL=postgresql://...` for PostgreSQL (Neon/Supabase free tier recommended).
- Leave `LLM_API_KEY` blank for deterministic mode (`$0.00`); set for `gemini`, `groq`, or `openrouter`.
- Set `WEATHER_ENABLED=0` for offline reproducible testing.

## 5. Running Tests & Evaluations

```sh
# Unit / policy tests (isolated temp SQLite DB)
python test_policy.py

# Full pytest suite (dataset, DB, auth, MCP contract, group orders, multi-turn & guardrail regressions)
python -m pytest tests -q --tb=short

# Live integration checks (start server with STEP_SECONDS=3 WEATHER_ENABLED=0 first)
CHECK_LIFECYCLE=1 python checks.py

# Evaluation suites
python evaluate.py --suite official --out verification/official.json
python evaluate.py --suite extended --out verification/extended.json
python evaluate.py --suite multiturn --out verification/multiturn.json
python evaluate.py --suite mcp --out verification/mcp.json
python evaluate.py --suite bonus --out verification/bonus.json
```

Defects `TG-001`–`TG-007` are resolved and covered by active regression tests. `TG-008` (incremental provider SSE token streaming) remains documented as an open P3 enhancement in [`docs/KNOWN_ISSUES.md`](KNOWN_ISSUES.md).
