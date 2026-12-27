# Twiggy Genie architecture

[Live application](https://twiggy-genie-vmxg.onrender.com/) · [Service health](https://twiggy-genie-vmxg.onrender.com/health) · [Repository](https://github.com/bharath7981/Twiggy.git)

Twiggy Genie runs the web UI, chat agent, commerce API, order simulator and FastMCP server in one FastAPI service. Genie uses the same eight ordering tools available to external assistants. The deployment evaluated on Render used the deterministic planner with PostgreSQL. Orders and payments are simulated.

## Request paths

```mermaid
flowchart TD
    UI["Browser and group guests"] --> API["FastAPI routes and authentication"]
    API --> Agent["Genie planner"]
    Agent -->|"Authenticated SDK client"| Gate["FastAPI bearer authentication at /mcp"]
    Client["External MCP client"] -->|"Streamable HTTP"| Gate
    Gate --> MCP["FastMCP tools"]
    MCP --> Commerce["Commerce and guardrails"]
    API -->|"Direct API operations"| Commerce
    Commerce --> DB["SQLAlchemy"]
    DB --> PG[("PostgreSQL on Neon")]
    DB --> SQLite[("SQLite for local development")]
    API -->|"Order updates over SSE"| UI
```

The two databases are deployment choices. Each running instance uses one database.

## Public MCP contract

Send a JSON profile to `POST /api/eval/token` on the deployed service to create a fresh evaluation user. Example body follows.

```json
{"diet":"veg","allergens":["peanut"],"city":"Hyderabad","budget":500}
```

Read the returned `token` and send it as `Authorization: Bearer <token>` to the Streamable HTTP endpoint at `https://twiggy-genie-vmxg.onrender.com/mcp`.

Initialize an MCP session and list the tools. The included Python client automates these steps.

| Operation | Tools |
| --- | --- |
| Find food | `search_restaurants`, `get_menu` |
| Manage the cart | `add_to_cart`, `view_cart` |
| Review and confirm | `preview_order`, `place_order` |
| Manage an order | `track_order`, `cancel_order` |

## How Genie decides when to ask

The planner uses the current message, conversation state, cart and recent orders. If a user says “make it two” with one unambiguous cart item, Genie can update that item. With multiple possible targets it asks which item to change. A request to show the cart is read-only. A request to order leads to a preview before placement.

The live evaluation used `GENIE_AGENT_MODE=deterministic` and `planner-v3`. Optional hybrid mode can route eligible requests to a configured model. The agent keeps selected intents on deterministic paths and checks tool permissions in code. It also reads planner state and recent orders directly from application services. The chat stream exposes tool activity while the planner works. Reply text is emitted after composition, so this is not incremental model-token generation.

## Checkout and consent

Why store confirmation IDs in the database? A model or client can submit a tool call even when the cart has changed. The service must independently verify that the submitted ID still corresponds to the authenticated user's current cart.

- `preview_order` locks the user, validates the cart and replaces any previous preview. It stores a random ID, the cart snapshot and a five-minute expiry.
- Genie displays the items, total and ETA, then waits for explicit approval. External clients are responsible for obtaining the same human consent. Possession of a valid ID alone cannot prove a human clicked “yes.”
- `place_order` locks the user again and validates ownership, ID, expiry, cart snapshot and current constraints. A stale or mismatched preview cannot authorize a changed cart.
- An explicit maximum total is a hard limit. Exceeding the profile's default budget or ₹2,000 triggers a second approval. The first valid submission rotates the ID without creating an order or extending the original expiry.
- Successful placement consumes the confirmation and clears the cart in the transaction. Two simultaneous submissions of the same ID cannot both create orders.

PostgreSQL uses a user-row lock through `SELECT ... FOR UPDATE`. SQLite uses `BEGIN IMMEDIATE` for writes. Both paths serialize competing checkout attempts.

## Identity, catalogue and shared orders

- **Identity.** Passwords use salted scrypt. Session records store SHA-256 token digests with a 24-hour lifetime. Protected routes derive the user from the bearer token. The order event stream rechecks the session on each loop and stops when it detects expiry or revocation.
- **Catalogue.** The database preserves raw restaurant descriptions for audit. The serving catalogue excludes them, keeping the eight injected descriptions out of tool results and model context. The commerce layer checks diet, declared allergens, city, availability, quantity, price limits and the single-restaurant cart rule.
- **Group orders.** A shared link lets guests join. Participant credentials are stored as digests. Item changes require host or participant authorization and ownership checks. The group event stream accepts a host bearer token or participant credential. Import into the host cart applies host restrictions and uses the standard checkout flow.
- **Storage.** SQLAlchemy maps 15 tables covering users, sessions, catalogue, carts, pending approvals, orders, groups, favourites, conversations and executions. Alembic revisions are under `migrations/versions/`. The seed process preserves the dataset's 120 restaurant IDs and 3,000 dish IDs. SQLite uses WAL, foreign keys and a five-second busy timeout.

## Delivery and order updates

The service computes Haversine distance from the user's coordinates, falling back to the city centre. The default travel speed is 20 km/h and can be changed with `DELIVERY_SPEED_KMPH`.

```text
dish ETA in minutes = prep_minutes + ceil(distance_km × 60 / speed_kmph)
cart ETA in minutes = maximum dish ETA in the cart
```

The simulator derives the stage from elapsed time since placement. Each step defaults to 20 seconds through `STEP_SECONDS`. The simulated timeline is independent of the estimated delivery time.

```mermaid
stateDiagram-v2
    PLACED --> ACCEPTED
    ACCEPTED --> PREPARING
    PREPARING --> OUT_FOR_DELIVERY
    OUT_FOR_DELIVERY --> DELIVERED
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
```

The server checks the current stage and ownership when cancellation arrives. Once preparation begins, it rejects cancellation. The UI receives updates over `/api/events`. Group activity uses `/api/group/{group_id}/events`.

## Evaluation evidence

These are recorded runs against the supplied and project-authored suites. The MCP judge is the project's own test harness. Hidden competition results are unknown.

| Suite | Local | Render |
| --- | ---: | ---: |
| Official dataset | 34/40 | 34/40 |
| Extended | 10/10 | 10/10 |
| Multi-turn | 15/15 | 15/15 |
| MCP scenarios | 15/15 | 15/15 |
| MCP schema checks | 41/41 | 41/41 |
| Bonus | 25/25 | 25/25 |

The official suite contained 40 rows with 13 distinct request texts. The Render run reported 85% success, zero detected constraint violations, 2.98 tool calls per case, 2,304.8 ms mean latency and 3,832.7 ms p95 latency. Reported model cost was USD 0 in deterministic mode. Hosting and database costs are outside that metric.

The Windows run recorded 342 pytest passes and one PostgreSQL-specific skip. Local policy tests passed 10/10 and integration checks passed 8/8 groups.

## Walkthrough example — an unavailable bulk order

Official row 5 asks for ten paneer biryanis in Pune. The local catalogue has no matching dish there. Genie asks whether to consider a substitute. The original follow-up lost the proposed search when the user answered “yes.”

The planner now saves the pending alternative in `alternative_text`. Consent to a substitute can lead to a new preview. It cannot place the order. The integration test in `checks.py` exercises that distinction and the two subsequent approvals for a high-value order.

Row 5 still counts as a miss. The follow-up improvement addresses a separate multi-turn failure. Rows 5, 6, 15 and 29 returned clarifications, and rows 20 and 34 returned refusals.

## Deployment and verification

Render serves HTTPS. Neon hosts PostgreSQL. In the tested configuration, the internal MCP client connects to the same service on port 10000. The public hostname must match the MCP host allowlist.

```dotenv
APP_ENV=production
GENIE_AGENT_MODE=deterministic
PORT=10000
MCP_URL=http://127.0.0.1:10000/mcp
PUBLIC_ORIGIN=https://twiggy-genie-vmxg.onrender.com
MCP_ALLOWED_HOSTS=twiggy-genie-vmxg.onrender.com
```

Set `DATABASE_URL` privately in the deployment environment. Optional model credentials belong in the same secret store. Keep tokens and connection strings out of logs and version control.

From the project root with the Python environment activated, run the following in PowerShell. The evaluation commands create test users and simulated activity.

```powershell
$base = "https://twiggy-genie-vmxg.onrender.com"
Invoke-RestMethod "$base/health"
python examples/mcp_client.py --base-url $base --list-tools
python evaluate.py --base-url $base --suite mcp
python evaluate.py --base-url $base --suite official --out remote_official.json
```

**Verification limits.** The bonus suite accepts live, cached or time-only weather results. Its score alone does not establish live Open-Meteo access or physical microphone operation. The recorded runs used the Python SDK client. A separate Cursor, Claude or Inspector demonstration and live model-provider testing remain unverified here.
