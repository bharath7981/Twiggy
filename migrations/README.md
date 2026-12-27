# Database Migrations (Alembic)

Migrations read `DATABASE_URL` (PostgreSQL) or `DB` (SQLite) directly from `config.py`.

## Upgrade (Fresh or Existing Populated DB)

```sh
alembic upgrade head
```

`0001_phase2_schema` is **idempotent and non-destructive**: on a fresh database it creates all 9 normalized tables with constraints and indexes; on an existing Phase 1 database it adds only the missing Phase 2 columns (`users.display_name`, `users.is_active`, `users.updated_at`, `sessions.revoked_at`, `cart_items.updated_at`) and index (`ix_sessions_expires_at`) without dropping or resetting any data.

## Backup & Recovery

- **SQLite:** copy `twiggy.db` (and stop writers or run `.backup`) before upgrading. Legacy v1 (`users.state`) databases are automatically backed up to `twiggy.db.v1.bak` on startup.
- **PostgreSQL (Neon):** create a branch/snapshot in the Neon console before applying future migrations.
