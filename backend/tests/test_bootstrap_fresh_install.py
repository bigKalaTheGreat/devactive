"""Fresh-install bootstrap tests — need a reachable PostgreSQL server.

Skipped when TEST_PG_URL (a maintenance-database URL on a disposable
server, e.g. postgresql+asyncpg://USER@HOST:PORT/postgres) is unset or
unreachable. When set, TEST_PG_NEON_HOST must exactly allowlist its Neon
endpoint hostname. These tests create and drop their own uniquely named
databases and never use the application's configured database.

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
from sqlalchemy.engine import make_url

HEAD_REVISION = "4a6b8c0d2e1f"

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(BACKEND_DIR, "scripts", "init_devactive_db.py")

_SAFE_NAME = re.compile(r"^[a-z0-9_]+$")
_MAX_DATABASE_CREATE_ATTEMPTS = 3


_SSLMODE_TO_SSL = {
    "require": True,
    "verify-ca": True,
    "verify-full": True,
    "prefer": True,
    "disable": False,
    "allow": False,
}

_SSL_TRUE = {"true", "1", "yes", "on", "require"}
_SSL_FALSE = {"false", "0", "no", "off", "disable", "none"}


def _normalize_url(url):
    """Normalize a PostgreSQL URL for asyncpg compatibility.

    - Removes channel_binding (unsupported by asyncpg).
    - Translates sslmode=require to ssl=require (asyncpg uses ssl, not sslmode).
    - Preserves TLS (never ssl=False).
    - Fails closed on conflicting ssl/sslmode settings.
    """
    parsed = make_url(url)
    query = dict(parsed.query or {})

    sslmode = query.pop("sslmode", None)
    ssl = query.pop("ssl", None)
    query.pop("channel_binding", None)

    sslmode_ssl = None
    if sslmode is not None:
        sslmode_ssl = _SSLMODE_TO_SSL.get(str(sslmode).strip().lower())

    ssl_ssl = None
    if ssl is not None:
        normalized = str(ssl).strip().lower()
        if normalized in _SSL_TRUE:
            ssl_ssl = True
        elif normalized in _SSL_FALSE:
            ssl_ssl = False

    if sslmode_ssl is not None and ssl_ssl is not None and sslmode_ssl != ssl_ssl:
        raise ValueError(
            "Conflicting SSL settings in database URL; refusing to connect."
        )

    if sslmode_ssl is True:
        ssl = "require"
    if ssl is not None:
        query["ssl"] = ssl

    return parsed.set(query=query).render_as_string(hide_password=False)


def _asyncpg_url(url):
    """Strip the SQLAlchemy driver suffix for direct asyncpg use."""
    return _normalize_url(url).replace("postgresql+asyncpg://", "postgresql://", 1)


def _target_database_url(url, name):
    parsed = make_url(_normalize_url(url))
    return (
        parsed.set(drivername="postgresql+asyncpg")
        .set(database=name)
        .render_as_string(hide_password=False)
    )


def _maintenance_url():
    url = os.environ.get("TEST_PG_URL")
    if not url:
        return None

    approved_host = os.environ.get("TEST_PG_NEON_HOST", "").strip().lower()
    if not approved_host:
        pytest.fail(
            "TEST_PG_NEON_HOST must explicitly allowlist the "
            "Neon test endpoint.",
            pytrace=False,
        )

    try:
        parsed = make_url(url)
    except Exception as exc:  # noqa: BLE001 - report only the exception type
        pytest.fail(
            f"TEST_PG_URL is invalid ({type(exc).__name__}); "
            "the connection string was not displayed.",
            pytrace=False,
        )

    host = (parsed.host or "").rstrip(".").lower()
    if host.endswith(".render.com") or host == "render.com":
        pytest.fail(
            "Render PostgreSQL endpoints are not permitted for this test.",
            pytrace=False,
        )
    if not host.endswith(".neon.tech"):
        pytest.fail(
            "TEST_PG_URL must use a Neon PostgreSQL endpoint.",
            pytrace=False,
        )
    if approved_host.endswith("."):
        approved_host = approved_host[:-1]
    if approved_host != host:
        pytest.fail(
            "TEST_PG_URL host does not match TEST_PG_NEON_HOST.",
            pytrace=False,
        )
    if not parsed.database:
        pytest.fail(
            "TEST_PG_URL must identify a maintenance database.",
            pytrace=False,
        )

    return url


async def _try_connect(url):
    try:
        return await asyncpg.connect(_asyncpg_url(url), timeout=10)
    except (OSError, asyncio.TimeoutError, asyncpg.PostgresConnectionError):
        return None
    except Exception as exc:  # noqa: BLE001 - never expose connection details
        pytest.fail(
            "Could not connect to the maintenance database "
            f"({type(exc).__name__}); connection details were not displayed.",
            pytrace=False,
        )


def _db_name(prefix):
    name = f"{prefix}_{uuid.uuid4().hex}"
    assert _SAFE_NAME.fullmatch(name)
    return name


async def _create_disposable_db(admin, prefix):
    for _ in range(_MAX_DATABASE_CREATE_ATTEMPTS):
        name = _db_name(prefix)
        try:
            await admin.execute(f'CREATE DATABASE "{name}"')
        except asyncpg.exceptions.DuplicateDatabaseError:
            continue
        except asyncpg.exceptions.InsufficientPrivilegeError:
            pytest.skip(
                "The TEST_PG_URL role lacks permission to create databases."
            )
        except Exception as exc:  # noqa: BLE001 - don't expose connection data
            pytest.fail(
                "Could not create disposable database "
                f"({type(exc).__name__}); no database will be dropped.",
                pytrace=False,
            )
        return name

    pytest.fail(
        "Could not allocate a unique disposable database after repeated "
        "name collisions.",
        pytrace=False,
    )


async def _with_disposable_db(url, prefix, body):
    admin = await _try_connect(url)
    if admin is None:
        pytest.skip(
            "PostgreSQL at the allowlisted TEST_PG_URL is unavailable."
        )
    created_name = None
    try:
        created_name = await _create_disposable_db(admin, prefix)
        target = _target_database_url(url, created_name)
        await body(target)
    finally:
        try:
            if created_name is not None:
                await admin.execute(f'DROP DATABASE "{created_name}"')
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
            constraints = await conn.fetch(
                "SELECT con.conname, cl.relname AS table_name, "
                "con.contype, con.confdeltype FROM pg_constraint con "
                "JOIN pg_class cl ON cl.oid = con.conrelid "
                "JOIN pg_namespace ns ON ns.oid = cl.relnamespace "
                "WHERE ns.nspname = 'public' AND con.contype IN ('p','u','f') "
                "ORDER BY 1"
            )
            by_name = {
                r["conname"]: {
                    "contype": _text(r["contype"]),
                    "confdeltype": _text(r["confdeltype"]),
                }
                for r in constraints
            }
            versions = await conn.fetch(
                "SELECT version_num FROM alembic_version ORDER BY version_num"
            )
            assert [row["version_num"] for row in versions] == [HEAD_REVISION]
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
                "verification_tasks",
                "verification_runs",
                "evaluations",
                "work_memos",
                "human_reviews",
                "correction_runs",
                "devices",
                "managed_projects",
                "project_authorizations",
                "task_deliveries",
                "execution_reports",
                "analyzer_sessions",
                "device_investigation_rounds",
                "device_investigation_evidence",
                "execution_protocol_requests",
                "execution_protocol_reports",
                "review_invalidations",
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
            experiences = await _columns(conn, "engineering_experiences")
            assert "verification_task_id" in experiences
            assert "investigation" in experiences
            assert "plan" in experiences
            attempts = await _columns(conn, "experience_attempts")
            assert "verification_run_id" in attempts
            assert "evaluation_id" in attempts
            assert "tool_operations_count" in attempts
            deliveries = await _columns(conn, "task_deliveries")
            assert "managed_project_id" in deliveries
            assert "device_id" in deliveries
            requests = await _columns(conn, "execution_protocol_requests")
            assert "delivery_id" in requests
            assert "request_digest" in requests
            assert "state" in requests
            reports = await _columns(conn, "execution_protocol_reports")
            assert "request_id" in reports
            assert "nonce" in reports
            assert "report_digest" in reports
            analyzer_sessions = await _columns(conn, "analyzer_sessions")
            assert "inference_source" in analyzer_sessions
            for constraint in (
                "fk_experiences_verification_task",
                "fk_attempts_verification_run",
                "fk_attempts_evaluation",
                "fk_execution_protocol_requests_delivery_id",
                "fk_execution_protocol_reports_attempt_id",
                "fk_execution_protocol_reports_request_id",
            ):
                assert by_name[constraint]["contype"] == "f"
        finally:
            await conn.close()

    await _with_disposable_db(base, "devactive_fresh", body)


@pytest.mark.asyncio
async def test_bootstrap_refuses_nonempty_database():
    base = _maintenance_url()
    if not base:
        pytest.skip("TEST_PG_URL is not set")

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

    await _with_disposable_db(base, "devactive_guarded", body)
