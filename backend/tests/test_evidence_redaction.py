"""Evidence secret-redaction tests (Stage 2 hardening).

All fixtures are synthetic values invented for these tests — no real
credentials, tokens, or keys. Covers assignments (including quoted
values with spaces), embedded URL credentials, bearer tokens, JWTs,
AWS-style keys, PEM blocks, and sanitization of tool errors and
structured validator output before persistence.
"""

import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import User
from app.main import app
from app.security.password import hash_password
from app.verification.runner import redact_secrets, sanitize_evidence


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"redact_{uuid.uuid4().hex[:8]}@test.com",
            username=f"redact_{uuid.uuid4().hex[:6]}",
            password_hash=hash_password(password),
            email_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user


async def delete_test_user(user_id: int) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(
            text(
                "DELETE FROM check_results WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM verification_runs WHERE user_id = :uid"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM verification_checks WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM acceptance_criteria WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM verification_tasks WHERE user_id = :uid"),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM users WHERE id = :uid"), {"uid": user_id}
        )
        await db.commit()


async def get_auth_token(email: str, password: str = "TestPass123!") -> str:
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/auth/login", data={"username": email, "password": password}
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["access_token"]


def auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# -------------------------------------------------------------------
# Unit: redaction patterns (synthetic values only)
# -------------------------------------------------------------------


def test_redact_assignment_values():
    assert redact_secrets('api_key = "s3cr3t-value"') == (
        'api_key = [REDACTED]'
    )
    assert redact_secrets("password=hunter2") == "password=[REDACTED]"


def test_redact_quoted_value_with_spaces():
    out = redact_secrets('{"password": "two words here"}')
    assert "two words here" not in out
    assert "[REDACTED]" in out


def test_redact_embedded_url_credentials():
    out = redact_secrets(
        "postgres://deploy:db-pass-9@db.internal:5432/app"
    )
    assert "db-pass-9" not in out
    assert "db.internal" in out
    assert "[REDACTED]@" in out


def test_redact_bearer_and_jwt():
    out = redact_secrets("Authorization: Bearer abcDEF123._-~/+=")
    assert "abcDEF123" not in out
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    out = redact_secrets(f"token {jwt}")
    assert jwt not in out
    assert "REDACTED_JWT" in out


def test_redact_aws_key_and_pem_block():
    out = redact_secrets("key AKIAIOSFODNN7EXAMPLE extra")
    assert "AKIAIOSFODNN7EXAMPLE" not in out
    pem = (
        "-----BEGIN PRIVATE KEY-----\n"
        "MIIEvwIBADANBgkqhkiG9w0BAQEFAASC\n"
        "FAKESYNTHETICKEYMATERIAL\n"
        "-----END PRIVATE KEY-----"
    )
    out = redact_secrets(f"header\n{pem}\nfooter")
    assert "FAKESYNTHETICKEYMATERIAL" not in out
    assert "REDACTED_PEM_BLOCK" in out
    assert "header" in out and "footer" in out


def test_sanitize_evidence_recurses_structures():
    evidence = {
        "excerpt": 'secret = "shh"',
        "tool_error": "read postgres://u:pw@h/db failed",
        "validator_result": {
            "valid": False,
            "error": {"message": "bad AKIAIOSFODNN7EXAMPLE key"},
        },
        "counts": [1, 2],
        "nothing": None,
    }
    clean = sanitize_evidence(evidence)
    assert "shh" not in str(clean)
    assert "pw@h" not in str(clean)
    assert "AKIAIOSFODNN7EXAMPLE" not in str(clean)
    assert clean["counts"] == [1, 2]
    assert clean["nothing"] is None


# -------------------------------------------------------------------
# End to end: persisted evidence is sanitized
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_persisted_evidence_sanitized(tmp_path, monkeypatch):
    await engine.dispose()
    monkeypatch.setattr(
        settings, "verification_project_roots", str(tmp_path)
    )
    root = tmp_path / "proj"
    root.mkdir()
    (root / "config.env").write_text(
        'DATABASE_URL="postgres://deploy:db-pass-9@db.internal:5432/app"\n'
        'API_TOKEN = "tok-abc-123"\n'
        "listen = true\n",
        encoding="utf-8",
    )
    (root / "broken.py").write_text(
        'password = "bad line here"(:\n', encoding="utf-8"
    )
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.post(
                "/verification/tasks",
                json={
                    "title": "Redaction task",
                    "criteria": [
                        {
                            "description": "config present",
                            "source_type": "spec",
                            "authority": "authoritative",
                            "checks": [
                                {
                                    "description": "config exists",
                                    "method": "file_presence",
                                    "target_ref": "config.env",
                                },
                                {
                                    "description": "broken parses",
                                    "method": "static_analysis",
                                    "target_ref": "broken.py",
                                },
                            ],
                        }
                    ],
                },
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            task_id = resp.json()["id"]
            run = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert run.status_code == 201, run.text
            body = run.json()
            dump = str(body)
            assert "db-pass-9" not in dump
            assert "tok-abc-123" not in dump
            assert "bad line here" not in dump
            by_method = {
                r["evidence"]["method"]: r for r in body["results"]
            }
            presence = by_method["file_presence"]
            assert presence["status"] == "pass"
            assert "db.internal" in presence["evidence"]["excerpt"]
            syntax = by_method["static_analysis"]
            assert syntax["status"] == "fail"
            stored = syntax["evidence"].get("validator_result", {})
            assert "file" not in stored
    finally:
        await delete_test_user(user.id)
