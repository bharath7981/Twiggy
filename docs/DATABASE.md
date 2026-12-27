# Database Architecture & Operations (`db.py`)

## 1. Engine Selection

Configured via `config.py` (`Settings`):
1. **`DATABASE_URL`** (production): PostgreSQL via `psycopg` 3 (`postgres://` and `postgresql://` normalized to `postgresql+psycopg://`). Recommended free serverless host: **[Neon](https://neon.tech)**.
2. **`DB`** (local/testing fallback): SQLite file path (default `twiggy.db`, WAL mode, `PRAGMA foreign_keys=ON`, `PRAGMA busy_timeout=5000`, `synchronous=NORMAL`).

## 2. Tables & Relationships

| Table | PK | Foreign Keys | Key Indexes / Constraints | Purpose |
|---|---|---|---|---|
| `users` | `id` | — | `email` UNIQUE (nullable for eval users) | Profile, credentials (`scrypt`), planner JSON state |
| `sessions` | `digest` | `user_id` → `users.id` (`CASCADE`) | `user_id` | 24h SHA-256 session digests |
| `restaurants` | `id` (`R001`–`R120`) | — | `city`, `cuisine` | Seeded catalogue (`raw_description` never exposed) |
| `dishes` | `id` (`D0001`–`D3000`) | `restaurant_id` → `restaurants.id` (`CASCADE`) | `restaurant_id`, `veg_type` | Seeded dishes |
| `cart_items` | `(user_id, dish_id)` | `users.id`, `dishes.id` (`CASCADE`) | Composite PK | Per-user active cart |
| `pending_confirmations` | `user_id` | `users.id` (`CASCADE`) | `confirmation_key` UNIQUE | 5-min preview token, stage 1/2, sorted cart snapshot |
| `orders` | `id` | `users.id` (`CASCADE`) | `(user_id, created_at)` | Immutable placed order snapshots & `cancelled` flag |
| `group_orders` | `id` | `host_user_id` → `users.id`, `restaurant_id` → `restaurants.id` | `host_user_id` | Shared-link group orders (`OPEN`/`LOADED`, 4h TTL) |
| `group_order_items` | `id` | `group_id` → `group_orders.id` (`CASCADE`), `dish_id` → `dishes.id` | `group_id` | Friend item picks with declared diet & allergens |

## 3. Seeding & Transaction Management

- **Idempotent seeding (`init_and_seed()`):** Inserts `restaurants` and `dishes` only when the corresponding table count is `0`. Safe across restarts.
- **Reads (`read_session()`):** Non-blocking; never acquires SQLite write locks (prevents SSE contention).
- **Writes (`write_session()`):** Atomic commit/rollback; issues `BEGIN IMMEDIATE` on SQLite.
- **Per-user locking (`lock_user()`):** Issues `SELECT ... FOR UPDATE` on PostgreSQL to prevent concurrent confirmation replay races.
- **Legacy v1 migration:** `_migrate_legacy_sqlite_if_needed()` detects legacy SQLite `users.state` tables, closes its handle safely, backs up to `*.v1.bak`, and creates the normalized v2 schema.

## 4. Migration Strategy (Planned for Phase 2)

- Phase 1 keeps the existing schema unchanged (no Alembic migration introduced yet to avoid unnecessary churn on the baseline).
- Phase 2 will introduce Alembic baseline migrations covering new tables (`conversations`, `conversation_messages`, `agent_runs`, `order_events`) and `group_order_items.participant_token_hash`, plus live PostgreSQL verification in CI.

## 5. Verification Status

- **SQLite WAL:** Verified via `tests/test_database.py`, `test_policy.py`, `checks.py`, and restart-persistence checks.
- **PostgreSQL:** URL normalization verified (`test_config_postgres_url_normalization`); **live PostgreSQL execution is pending** (added as a CI service job in `.github/workflows/test.yml`, requires Docker/Neon URL locally).
