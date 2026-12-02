# Legacy SQL Migrations — DEPRECATED

> **Notice:** `backend/migrations/` (`0001_initial_schema.sql` through `0011_enable_rls_and_security_policies.sql`) and `backend/migrate.py` are **deprecated** and retained solely as historical reference. **Do not delete these files**, and **do not execute them against active databases**.

## Supported Migration Path

**Alembic** (`backend/alembic/` and `backend/alembic.ini`) is the **only supported database schema migration mechanism** for Legal Analyzer.

```bash
cd backend
alembic upgrade head
```

## Why `migrate.py` and `0001..0011.sql` Conflict with Alembic

1. **Independent Version Tracking:** `migrate.py` and the raw `.sql` scripts do not read or update Alembic's `alembic_version` table. Running them out-of-band causes schema drift between what Postgres contains and what Alembic believes is applied.
2. **Duplicate Object & Constraint Collisions:** Subsequent `alembic upgrade` revisions will fail with already-exists or mismatched constraint errors if `0001..0011.sql` were applied separately.
3. **Experimental Analytics Schema Divergence:** Files such as `0008_analytics_star_schema.sql` and `0009_analytics_views_window_functions.sql` represent experimental analytics extensions and may not match the core OLTP ORM models in `backend/app/models/`.
4. **Row-Level Security Policy Drift:** `0011_enable_rls_and_security_policies.sql` can override or diverge from environment-specific Supabase RLS configuration managed through Alembic revisions.
