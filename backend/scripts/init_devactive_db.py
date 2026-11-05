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

FOUNDATIONAL_TABLES = ("users", "conversations", "messages")

# Pre-migration shape, reconstructed from the model definitions minus
# every column added by later Alembic revisions (fd900ba7badc adds the
# VIP columns, 9c1e4a7f2b5d the auth columns, 2dd86a86d155/7af35e88ed29/
# 6d3caf41ff50 the conversation summary columns). No server defaults:
# the application always supplies values, matching the original schema.
DDL_STATEMENTS = (
    """CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    username VARCHAR(100) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
)""",
    """CREATE TABLE conversations (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    title VARCHAR(255),
    created_at TIMESTAMPTZ NOT NULL
)""",
    "CREATE INDEX ix_conversations_user_id ON conversations (user_id)",
    """CREATE TABLE messages (
    id SERIAL PRIMARY KEY,
    conversation_id INTEGER NOT NULL
        REFERENCES conversations (id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
)""",
    "CREATE INDEX ix_messages_conversation_id ON messages (conversation_id)",
)


async def _public_tables(conn) -> list[str]:
    result = await conn.exec_driver_sql(
        "SELECT tablename FROM pg_tables "
        "WHERE schemaname = 'public' ORDER BY 1"
    )
    return list(result.scalars().all())


async def bootstrap(database_url: str, check_only: bool = False) -> int:
    """Create the foundational tables, or refuse when not applicable."""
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
            "The database is empty; bootstrap is required before "
            "running Alembic migrations."
        )
        return 0

    print(
        "Creating foundational tables: "
        + ", ".join(FOUNDATIONAL_TABLES)
        + " ..."
    )

    engine = create_async_engine(database_url, connect_args={"timeout": 10})

    try:
        async with engine.begin() as conn:
            for statement in DDL_STATEMENTS:
                await conn.exec_driver_sql(statement)
    except Exception as exc:  # noqa: BLE001 - transaction rolled back
        print(f"Bootstrap failed; no changes were kept: {exc}")
        return 1
    finally:
        await engine.dispose()

    print(
        "Bootstrap complete. Run 'alembic upgrade head' next to apply "
        "the remaining migrations."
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
