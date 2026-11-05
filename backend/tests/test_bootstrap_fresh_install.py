"""Fresh-install bootstrap tests — need a reachable PostgreSQL server.

Skipped when TEST_PG_URL (a maintenance-database URL on a disposable
server, e.g. postgresql+asyncpg://USER@HOST:PORT/postgres) is unset or
unreachable. These tests create and drop their own uniquely named
databases and never touch the application's configured database.

Covers: bootstrap creates exactly the three foundational tables with
the pre-migration shape, refuses non-empty databases without changing
them, and `alembic upgrade head` reaches the single head afterwards.
"""

import asyncio
import os
import re
import subprocess
import sys
import uuid

import asyncpg
import pytest

HEAD_REVISION = "a3f8c2e9d4b7"

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(BACKEND_DIR, "scripts", "init_devactive_db.py")

_SAFE_NAME = re.compile(r"^[a-z0-9_]+$")


def _asyncpg_url(url):
    """Strip the SQLAlchemy driver suffix for direct asyncpg use."""
    return re.sub(r"^postgresql\+[a-z0-9_]+://", "postgresql://", url)


def _maintenance_url():
    return os.environ.get("TEST_PG_URL")


async def _try_connect(url):
    try:
        return await asyncpg.connect(_asyncpg_url(url), timeout=10)
    except Exception:  # noqa: BLE001 - unreachable server means skip
        return None


def _db_name(prefix):
    name = f"{prefix}_{uuid.uuid4().hex[:8]}"
    assert _SAFE_NAME.match(name)
    return name


async def _with_disposable_db(url, name, body):
    admin = await _try_connect(url)
    if admin is None:
        pytest.skip("PostgreSQL server unavailable (TEST_PG_URL)")
    try:
        try:
            await admin.execute(f'CREATE DATABASE "{name}"')
        except Exception:  # noqa: BLE001 - e.g. missing CREATEDB
            pytest.skip("Cannot create disposable database")
        target = re.sub(r"/[^/]*$", f"/{name}", url)
        target_pg = _asyncpg_url(target)
        await body(target)
    finally:
        try:
            await admin.execute(f'DROP DATABASE IF EXISTS "{name}"')
        finally:
            await admin.close()


def _run_script(database_url):
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    return subprocess.run(
        [sys.executable, SCRIPT],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _run_alembic(database_url, *args):
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


async def _tables(conn):
    rows = await conn.fetch(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1"
    )
    return sorted(r["tablename"] for r in rows)


async def _columns(conn, table):
    rows = await conn.fetch(
        "SELECT column_name, data_type, character_maximum_length, "
        "is_nullable, column_default FROM information_schema.columns "
        "WHERE table_name = $1 ORDER BY ordinal_position",
        table,
    )
    return {
        r["column_name"]: (
            r["data_type"],
            r["character_maximum_length"],
            r["is_nullable"],
            r["column_default"],
        )
        for r in rows
    }


@pytest.mark.asyncio
async def test_bootstrap_then_upgrade_reaches_head():
    base = _maintenance_url()
    if not base:
        pytest.skip("TEST_PG_URL is not set")
    name = _db_name("devactive_fresh")

    async def body(target):
        target_pg = _asyncpg_url(target)
        proc = await asyncio.get_event_loop().run_in_executor(
            None, _run_script, target
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr

        conn = await asyncpg.connect(target_pg, timeout=10)
        try:
            assert await _tables(conn) == [
                "conversations",
                "messages",
                "users",
            ]

            users = await _columns(conn, "users")
            assert set(users) == {
                "id",
                "email",
                "username",
                "password_hash",
                "created_at",
            }
            assert users["email"][:3] == ("character varying", 255, "NO")
            assert users["username"][:3] == ("character varying", 100, "NO")
            assert users["password_hash"][:3] == (
                "character varying",
                255,
                "NO",
            )
            assert users["created_at"][0] == "timestamp with time zone"

            conv = await _columns(conn, "conversations")
            assert set(conv) == {"id", "user_id", "title", "created_at"}
            assert conv["user_id"][0] == "integer"

            msg = await _columns(conn, "messages")
            assert set(msg) == {
                "id",
                "conversation_id",
                "role",
                "content",
                "created_at",
            }
            assert msg["role"][:3] == ("character varying", 20, "NO")

            constraints = await conn.fetch(
                "SELECT con.conname, cl.relname AS table_name, "
                "con.contype, con.confdeltype FROM pg_constraint con "
                "JOIN pg_class cl ON cl.oid = con.conrelid "
                "JOIN pg_namespace ns ON ns.oid = cl.relnamespace "
                "WHERE ns.nspname = 'public' AND con.contype IN ('p','u','f') "
                "ORDER BY 1"
            )
            def _text(value):
                return (
                    value.decode()
                    if isinstance(value, (bytes, bytearray))
                    else value
                )

            by_name = {
                r["conname"]: {
                    "contype": _text(r["contype"]),
                    "confdeltype": _text(r["confdeltype"]),
                }
                for r in constraints
            }
            assert by_name["users_pkey"]["contype"] == "p"
            assert by_name["users_email_key"]["contype"] == "u"
            assert by_name["users_username_key"]["contype"] == "u"
            assert by_name["conversations_user_id_fkey"]["confdeltype"] == "c"
            assert by_name["messages_conversation_id_fkey"]["confdeltype"] == "c"

            indexes = await conn.fetch(
                "SELECT indexname FROM pg_indexes "
                "WHERE schemaname = 'public' ORDER BY 1"
            )
            names = {r["indexname"] for r in indexes}
            assert "ix_conversations_user_id" in names
            assert "ix_messages_conversation_id" in names
        finally:
            await conn.close()

        up = await asyncio.get_event_loop().run_in_executor(
            None, _run_alembic, target, "upgrade", "head"
        )
        assert up.returncode == 0, up.stdout + up.stderr

        conn = await asyncpg.connect(target_pg, timeout=10)
        try:
            assert "a3f8c2e9d4b7" in (
                await conn.fetchval("SELECT version_num FROM alembic_version")
            )
            tables = await _tables(conn)
            for expected in (
                "users",
                "conversations",
                "messages",
                "engineering_experiences",
                "experience_attempts",
                "reusable_knowledge",
                "email_auth_tokens",
                "email_auth_rate_limits",
            ):
                assert expected in tables
            users = await _columns(conn, "users")
            assert "email_verified" in users
            assert "auth_version" in users
            assert "is_vip" in users
            assert "vip_expires_at" in users
            conv = await _columns(conn, "conversations")
            assert "updated_at" in conv
            assert "summary" in conv
            assert "summary_message_id" in conv
        finally:
            await conn.close()

    await _with_disposable_db(base, name, body)


@pytest.mark.asyncio
async def test_bootstrap_refuses_nonempty_database():
    base = _maintenance_url()
    if not base:
        pytest.skip("TEST_PG_URL is not set")
    name = _db_name("devactive_guarded")

    async def body(target):
        target_pg = _asyncpg_url(target)
        conn = await asyncpg.connect(target_pg, timeout=10)
        try:
            await conn.execute(
                "CREATE TABLE preexisting (id SERIAL PRIMARY KEY, note TEXT)"
            )
            await conn.execute(
                "INSERT INTO preexisting (note) VALUES ('do not touch')"
            )
        finally:
            await conn.close()

        proc = await asyncio.get_event_loop().run_in_executor(
            None, _run_script, target
        )
        assert proc.returncode == 2, proc.stdout + proc.stderr
        assert "Refusing" in proc.stdout or "refusing" in proc.stdout.lower()

        conn = await asyncpg.connect(target_pg, timeout=10)
        try:
            assert await _tables(conn) == ["preexisting"]
            assert await conn.fetchval(
                "SELECT note FROM preexisting"
            ) == "do not touch"
        finally:
            await conn.close()

    await _with_disposable_db(base, name, body)
