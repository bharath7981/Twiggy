# Twiggy Genie

Order food from the Genie web app or an MCP client. Both use the same commerce service for menu search, dietary restrictions, cart changes and checkout. The catalogue covers 120 restaurants and 3,000 dishes in Bengaluru, Chennai, Delhi, Hyderabad, Mumbai and Pune. All orders and payments are simulated.

[Try the live app](https://twiggy-genie-vmxg.onrender.com/) · [Check service health](https://twiggy-genie-vmxg.onrender.com/health) · [Architecture and walkthrough](ARCHITECTURE.md) · [Evaluation reports](reports/submission/)

## Public interface

| Endpoint | Address |
| --- | --- |
| Streamable HTTP | `https://twiggy-genie-vmxg.onrender.com/mcp` |
| Create an evaluation user | `POST https://twiggy-genie-vmxg.onrender.com/api/eval/token` |

**Recorded deployment results** — 34/40 official cases passed with zero reported constraint violations. The project's MCP judge passed 15/15 scenarios and 41/41 schema checks. See [results and all six misses](#evaluation-results).

## Try a conversation

Open the [live app](https://twiggy-genie-vmxg.onrender.com/) and choose **Try demo** for a vegetarian profile in Bengaluru with a peanut exclusion. Send each message separately.

1. “Show me vegetarian food under ₹500 that arrives within 30 minutes. I’m allergic to peanuts.”
2. If there are matches, “Add the cheapest matching item to my cart.”
3. “Show my cart and total.”
4. “Preview my order.”

Check the dish, total and ETA against the live cart. Expand the tool trace to see what Genie called. Reply `yes` only if you want to place the simulated order. You can then ask “Where is my order?” or request cancellation before preparation begins.

The app also supports shared group carts, favourites, recent-order suggestions, Hinglish input and browser voice controls. Time-of-day suggestions still work when weather data is unavailable.

## Connect an MCP client

### Get a test token

Each request creates a fresh user and returns `{"token":"..."}`. Sessions expire after 24 hours. The supported diet values are `veg`, `jain`, `eggetarian` and `nonveg`.

**PowerShell** — keep the token in the current terminal for the included Python client.

```powershell
$base = "https://twiggy-genie-vmxg.onrender.com"
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Hyderabad","budget":500}'
$session = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType "application/json" -Body $profile
$env:TWIGGY_TOKEN = $session.token
```

**Bash** — this example uses Python to extract the token from JSON.

```bash
base="https://twiggy-genie-vmxg.onrender.com"
TWIGGY_TOKEN=$(curl -fsS "$base/api/eval/token" \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Hyderabad","budget":500}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
export TWIGGY_TOKEN
```

### Run the included SDK client

After installing dependencies, run these from the repository root in the same terminal. The client reads `TWIGGY_TOKEN`. If you omit it, the client creates an evaluation user automatically for each invocation.

```bash
python examples/mcp_client.py --base-url "$base" --list-tools
python examples/mcp_client.py --base-url "$base" --demo
```

At the checkout prompt, type `yes` to confirm or decline to keep the cart. Wait for the shell prompt before entering another command. When switching between local and hosted servers, request a fresh token from the target server.

### Configure an external assistant

In MCP Inspector, select **Streamable HTTP**, enter the public MCP URL and set the `Authorization` header to `Bearer <token>`. For clients that accept a JSON server entry, use the following template in private client settings. Replace the placeholder with the returned token. Never commit a real token.

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://twiggy-genie-vmxg.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer REPLACE_ME"
      }
    }
  }
}
```

| Tool | Purpose | Required input |
| --- | --- | --- |
| `search_restaurants` | Find open kitchens and matching dishes | None |
| `get_menu` | Read a restaurant's menu | `restaurant_id` |
| `add_to_cart` | Add a dish subject to profile and cart rules | `dish_id` |
| `view_cart` | Inspect items, total and ETA | None |
| `preview_order` | Validate the cart and issue a confirmation ID | None |
| `place_order` | Submit an approved preview | `confirmation_id` |
| `track_order` | Check order progress | None |
| `cancel_order` | Cancel an eligible order owned by this user | `order_id` |

See the [MCP contract](docs/MCP_CONTRACT.md) for optional inputs and response schemas.

## How checkout works

- **Search and cart.** The service enforces diet, declared allergens, location, restaurant availability and single-restaurant carts. It excludes raw restaurant descriptions from model and tool context. Delivery estimates combine preparation time with travel time based on Haversine distance.
- **Consent.** Show the preview and wait for explicit approval. The server binds each confirmation ID to the user and cart snapshot for five minutes. It rejects expired, stale or replayed IDs. External clients must collect human approval themselves.
- **Budget.** An explicit spending limit is a hard constraint. Exceeding the default profile budget or ₹2,000 requires a second approval. When `requires_second_confirmation` is `true`, show the reason and use the new ID only after a second affirmative response.
- **Tracking.** Server-Sent Events deliver updates through `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`. The simulator advances every 20 seconds by default. Only the first two stages allow cancellation. Genie asks for clarification if the target is ambiguous and checks eligibility again at cancellation.

## Run locally

Use Python 3.11 or 3.12. The app starts with SQLite and the bundled dataset. No model key or external database is required. Run commands from the directory containing `main.py`.

```bash
git clone https://github.com/bharath7981/Twiggy.git
cd Twiggy
```

### Windows PowerShell

For a one-click launch, double-click `start.bat`. For development and tests, use the following commands. If your existing environment is named `venv`, activate it with `.\venv\Scripts\Activate.ps1` and skip the first two lines.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### Linux and macOS

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
test -f .env || cp .env.example .env
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open the [local app](http://127.0.0.1:8000/) or [local health endpoint](http://127.0.0.1:8000/health). Use `http://127.0.0.1:8000` as the local base URL. If you change the port, update both `MCP_URL` and `PUBLIC_ORIGIN` to match.

## Runtime configuration

FastAPI serves the HTML, CSS and JavaScript frontend, the commerce API and the FastMCP server in one process. SQLAlchemy 2 uses SQLite WAL locally or PostgreSQL through `psycopg` 3. The Dockerfile runs Python 3.12. The [CI workflow](.github/workflows/test.yml) defines SQLite and PostgreSQL jobs.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Leave empty for local SQLite. Configure a private PostgreSQL connection string for deployment. |
| `GENIE_AGENT_MODE` | Use `deterministic` to reproduce the recorded runs. Use `auto` for optional hybrid routing. |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | Optional provider settings for Gemini, Groq or OpenRouter. Keep credentials private. |
| `MCP_URL` | Internal SDK address. Local default is `http://127.0.0.1:8000/mcp`. |
| `PUBLIC_ORIGIN` | Exact public origin, including scheme, without a trailing slash. |
| `MCP_ALLOWED_HOSTS` | Comma-separated additional hostnames, without schemes or paths. |
| `STEP_SECONDS`, `WEATHER_ENABLED`, `RATE_LIMIT_PER_MIN` | Simulator interval, live weather switch and request limit. |

For the Render deployment, the public origin is `https://twiggy-genie-vmxg.onrender.com` and the internal client uses `http://127.0.0.1:10000/mcp` with `PORT=10000`. If MCP initialization returns HTTP `421`, check the host in the service logs against the configured public origin and allowed hosts. Keep host validation enabled.

## Reproduce the tests

Use a fresh checkout with development dependencies installed and no production credentials. Tests create users and simulated orders. The PostgreSQL integration test runs migrations and requires a disposable database. With SQLite alone it skips.

**Terminal 1** — stop any server already using port 8000. Activate the environment, then start a disposable local instance in PowerShell.

```powershell
$env:APP_ENV = "testing"
$env:DB = Join-Path $env:TEMP ("twiggy-" + [guid]::NewGuid().ToString() + ".db")
$env:DATABASE_URL = "sqlite:///" + $env:DB.Replace('\','/')
$env:GENIE_AGENT_MODE = "deterministic"
$env:WEATHER_ENABLED = "0"
$env:STEP_SECONDS = "2"
$env:RATE_LIMIT_PER_MIN = "5000"
$env:PUBLIC_ORIGIN = "http://127.0.0.1:8000"
$env:MCP_URL = "http://127.0.0.1:8000/mcp"
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

**Terminal 2** — activate the same environment from the project root. Save new results separately from the reference reports.

```powershell
Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
$env:BASE = "http://127.0.0.1:8000"
$env:CHECK_LIFECYCLE = "1"
$out = Join-Path $env:TEMP ("twiggy-results-" + [guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $out
python test_policy.py
python -m pytest tests -q --tb=short
python checks.py
python evaluate.py --suite official --out "$out/official.json"
python evaluate.py --suite extended --out "$out/extended.json"
python evaluate.py --suite multiturn --out "$out/multiturn.json"
python evaluate.py --suite mcp --out "$out/mcp_judge_results.json"
python evaluate.py --suite bonus --out "$out/bonus_results.json"
```

Run the five suites separately to print all summaries. To evaluate a deployed test instance, add `--base-url https://twiggy-genie-vmxg.onrender.com` to each `evaluate.py` command. The MCP and bonus runners use the output directory and choose their own filenames.

## Evaluation results

The following runs used the deterministic planner. The hosted metrics come from the Render deployment with PostgreSQL. Local timings come from the linked reference reports. Latency varies between runs.

| Run | Passed | Reported violations | Mean tool calls | Mean latency | P95 latency | Model cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Render · official | 34/40 (85%) | 0 | 2.98 | 2,304.8 ms | 3,832.7 ms | $0.00 |
| Render · extended | 10/10 | 0 | 3.50 | 2,495.4 ms | 3,492.9 ms | $0.00 |
| [Local · official](reports/submission/official.json) | 34/40 | 0 | 2.98 | 793.9 ms | 1,765.6 ms | $0.00 |
| [Local · extended](reports/submission/extended.json) | 10/10 | 0 | 3.50 | 1,234.7 ms | 1,788.9 ms | $0.00 |

| Additional checks | Local report | Render |
| --- | ---: | ---: |
| Multi-turn conversations | [15/15](reports/submission/multiturn.json) | 15/15 |
| Project MCP judge | [15/15](reports/submission/mcp_judge_results.json) | 15/15 |
| MCP schema validations | [41/41](reports/submission/mcp_judge_results.json) | 41/41 |
| Bonus scenarios | [25/25](reports/submission/bonus_results.json) | 25/25 |

The official dataset contains 40 rows with 13 distinct request texts. All six misses remain in the denominator. The [catalogue analysis](docs/DATASET_REPORT.md) identifies the missing inventory.

| Official rows | Request | Outcome |
| --- | --- | --- |
| 5 | Ten paneer biryanis in Pune | Asked about a substitute |
| 6 | Order from Spice House 7 | Asked for clarification because the restaurant was absent |
| 15, 29 | Chicken biryani in Delhi or Pune | Asked for clarification |
| 20, 34 | Dessert under ₹150 in Mumbai or Hyderabad | Declined the unavailable request |

For row 5, Genie now preserves the proposed alternative across turns. Accepting the substitute leads to a preview. The high-value checkout still needs two fresh approvals. The [integration checks](checks.py) cover this recovery path.

### Other verification and limits

Windows with SQLite recorded 342 pytest passes and one PostgreSQL skip. The [Linux verification](reports/submission/verification.json) recorded 343 passes across separate batches including a temporary PostgreSQL test. Local policy checks passed 10/10 and [integration groups](reports/submission/integration.txt) passed 8/8.

The Python SDK client connected over protocol `2025-11-25`. These results cover the project's own tests. Hidden judge cases and interactive Cursor or Inspector sessions remain unverified.

Tool events stream during execution. Reply text is emitted after composition. The recorded runs did not use a live LLM. Model cost excludes hosting and database charges.

Bonus tests exercise simulated speech transcripts and accept live, cached or time-only weather. A passing score alone does not verify microphone hardware or live weather availability.

## Further reading

[Windows walkthrough](START_HERE.md) · [Architecture](ARCHITECTURE.md) · [Database and migrations](docs/DATABASE.md) · [MCP contract](docs/MCP_CONTRACT.md) · [Development guide](docs/DEVELOPMENT.md)
