"""Guarded foundational database bootstrap for DevActive.

Creates ONLY the three foundational tables that predate the Alembic
history (``users``, ``conversations``, ``messages``) in their exact
pre-migration shape, so a fresh database can run
``alembic upgrade head`` afterwards.

Safety rules (never bypassed):
- Refuses to run when the database already contains any tables.
- Never drops, truncates, resets or alters existing tables.
- Never calls ``Base.metadata.create_all()``.
- Never creates knowledge, email-auth or rate-limit tables; Alembic
  owns every schema change after this bootstrap.
- Never prints connection strings or credentials.

Usage:
    export DATABASE_URL="postgresql+asyncpg://USER@HOST:PORT/EMPTY_DB"
    python backend/scripts/init_devactive_db.py [--check]

Exit codes: 0 success (or already-correct in --check mode),
1 configuration/connection/execution error,
2 database is not empty (bootstrap refused).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)

# Alembic owns every schema change: the foundational tables
# (``users``, ``conversations``, ``messages``) are created by the root
# and early Alembic revisions (``45f58e4222b7``, ``35b48dd941e1``), so
# this bootstrap must NOT create them. Creating them here would collide
# with ``alembic upgrade head`` (DuplicateTableError) and prevent a
# fresh database from reaching the head revision. This script's only job
# is to guard against running against a non-empty database.
FOUNDATIONAL_TABLES = ("users", "conversations", "messages")


async def _public_tables(conn) -> list[str]:
    result = await conn.exec_driver_sql(
        "SELECT tablename FROM pg_tables "
        "WHERE schemaname = 'public' ORDER BY 1"
    )
    return list(result.scalars().all())


async def bootstrap(database_url: str, check_only: bool = False) -> int:
    """Guard a fresh database, then defer all schema to Alembic.

    Refuses to run when the database already contains any tables.
    Never creates, drops, truncates, or alters tables: Alembic owns
    every schema change. Returns 0 when the database is empty and ready
    for ``alembic upgrade head``, 2 when it is not empty.
    """
    from sqlalchemy.ext.asyncio import create_async_engine

    try:
        engine = create_async_engine(
            database_url, connect_args={"timeout": 10}
        )
    except Exception as exc:  # noqa: BLE001 - report, never leak the URL
        print(f"Invalid database configuration: {exc}")
        return 1

    try:
        async with engine.connect() as conn:
            existing = await _public_tables(conn)
    except Exception as exc:  # noqa: BLE001 - e.g. unreachable host
        print(f"Could not connect to the database: {exc}")
        return 1
    finally:
        await engine.dispose()

    if existing:
        print(
            "Refusing bootstrap: the database is not empty. "
            f"Found tables: {', '.join(existing)}. "
            "This script only initializes completely fresh databases and "
            "never modifies existing ones."
        )
        return 2

    if check_only:
        print(
            "The database is empty; Alembic owns all schema changes. "
            "Run 'alembic upgrade head' next."
        )
        return 0

    print(
        "Database is empty; no tables created by bootstrap. "
        "Run 'alembic upgrade head' to apply the migration graph."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Initialize a fresh DevActive database with the "
        "foundational tables only."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Report whether bootstrap is needed without changing anything.",
    )
    args = parser.parse_args(argv)

    try:
        from app.core.config import settings  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        print(f"Could not load application configuration: {exc}")
        return 1

    return asyncio.run(bootstrap(settings.database_url, check_only=args.check))


if __name__ == "__main__":
    sys.exit(main())
