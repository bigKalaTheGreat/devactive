"""Stage 1 — Verification foundation tests.

Covers:
- Task creation (auth, validation, nested criteria/checks)
- Ownership isolation (per-user tasks, 403/401 handling)
- Ground-truth provenance (agent suggestions stay agent_proposed)
- Frozen criteria immutability (approved rows reject writes)
- Checklist relationships (criterion -> checks nesting)

Pure validation tests run without a database. API tests use the
project's PostgreSQL test path like the Phase 1 knowledge tests and
clean up every row they create.
"""

import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.database.connection import AsyncSessionLocal, engine
from app.database.models import User
from app.main import app
from app.security.password import hash_password
from app.verification.service import (
    FrozenCriterionError,
    ensure_not_frozen,
    validate_check_method,
    validate_criterion_provenance,
    validate_criterion_status,
)


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"verify_{uuid.uuid4().hex[:8]}@test.com",
            username=f"verify_{uuid.uuid4().hex[:6]}",
            password_hash=hash_password(password),
            email_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user


async def delete_test_user(user_id: int) -> None:
    from sqlalchemy import text

    async with AsyncSessionLocal() as db:
        # Children first (Stage 1 tables), then the user row.
        await db.execute(
            text(
                "DELETE FROM verification_checks "
                "WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM acceptance_criteria "
                "WHERE task_id IN "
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
# Pure validation — no database required
# -------------------------------------------------------------------


def test_provenance_accepts_authoritative_user_requirement():
    validate_criterion_provenance("user_requirement", "authoritative")


def test_provenance_accepts_supporting_documentation():
    validate_criterion_provenance("documentation", "supporting")


def test_provenance_accepts_agent_suggestion_as_proposed():
    validate_criterion_provenance("agent_suggestion", "agent_proposed")


def test_provenance_rejects_agent_suggestion_as_authoritative():
    with pytest.raises(ValueError, match="agent_proposed"):
        validate_criterion_provenance(
            "agent_suggestion", "authoritative"
        )


def test_provenance_rejects_authoritative_without_authoritative_source():
    with pytest.raises(ValueError, match="authoritative"):
        validate_criterion_provenance(
            "agent_suggestion", "authoritative"
        )
    with pytest.raises(ValueError, match="Invalid source_type"):
        validate_criterion_provenance("hearsay", "supporting")


def test_criterion_status_validation():
    validate_criterion_status("proposed")
    validate_criterion_status("approved")
    with pytest.raises(ValueError, match="Invalid criterion status"):
        validate_criterion_status("verified")


def test_check_method_validation():
    validate_check_method("test")
    validate_check_method("human_judgment")
    with pytest.raises(ValueError, match="Invalid check method"):
        validate_check_method("vibes")


def test_ensure_not_frozen_rejects_approved():
    class _Stub:
        id = 1
        status = "approved"

    with pytest.raises(FrozenCriterionError, match="immutable"):
        ensure_not_frozen(_Stub())

    class _Draft:
        id = 2
        status = "proposed"

    ensure_not_frozen(_Draft())  # must not raise

    class _Superseded:
        id = 3
        status = "superseded"

    with pytest.raises(FrozenCriterionError, match="immutable"):
        ensure_not_frozen(_Superseded())


# -------------------------------------------------------------------
# API — requires PostgreSQL (same path as Phase 1 knowledge tests)
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_task_with_nested_checklist():
    await engine.dispose()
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
                    "title": "Fix password reset",
                    "objective": "Expired tokens are rejected",
                    "original_request": "Make reset tokens safe",
                    "criteria": [
                        {
                            "description": "Expired reset token is rejected",
                            "source_type": "user_requirement",
                            "authority": "authoritative",
                            "is_mandatory": True,
                            "checks": [
                                {
                                    "description": "Submit expired token",
                                    "method": "test",
                                    "expected_result": "rejected",
                                },
                                {
                                    "description": "Review expiry handling",
                                    "method": "file_presence",
                                    "is_mandatory": False,
                                    "weight": 0.3,
                                },
                            ],
                        }
                    ],
                },
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["title"] == "Fix password reset"
            assert body["user_id"] == user.id
            assert len(body["criteria"]) == 1
            criterion = body["criteria"][0]
            assert criterion["authority"] == "authoritative"
            assert criterion["source_type"] == "user_requirement"
            assert len(criterion["checks"]) == 2
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_create_task_validation():
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.post(
                "/verification/tasks",
                json={"title": ""},
                headers=auth_headers(token),
            )
            assert resp.status_code == 422, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_ownership_isolation():
    await engine.dispose()
    owner = await create_test_user()
    stranger = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    stranger_token = await get_auth_token(stranger.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await client.post(
                "/verification/tasks",
                json={"title": "Private task"},
                headers=auth_headers(owner_token),
            )
            assert created.status_code == 201, created.text
            task_id = created.json()["id"]

            # Another user cannot read it.
            denied = await client.get(
                f"/verification/tasks/{task_id}",
                headers=auth_headers(stranger_token),
            )
            assert denied.status_code == 403, denied.text

            # Another user cannot modify its checklist.
            denied_write = await client.post(
                f"/verification/tasks/{task_id}/checklist",
                json={
                    "criteria": [
                        {
                            "description": "Injected",
                            "source_type": "user_requirement",
                            "authority": "authoritative",
                        }
                    ]
                },
                headers=auth_headers(stranger_token),
            )
            assert denied_write.status_code == 403, denied_write.text

            # Unauthenticated requests are rejected.
            anon = await client.get(f"/verification/tasks/{task_id}")
            assert anon.status_code in (401, 403), anon.text
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_agent_suggestion_cannot_be_authoritative_via_api():
    await engine.dispose()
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
                    "title": "Agent-authored ground truth",
                    "criteria": [
                        {
                            "description": "Agent invented this",
                            "source_type": "agent_suggestion",
                            "authority": "authoritative",
                        }
                    ],
                },
                headers=auth_headers(token),
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_frozen_criterion_rejects_writes():
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await client.post(
                "/verification/tasks",
                json={
                    "title": "Freezable task",
                    "criteria": [
                        {
                            "description": "Token expiry enforced",
                            "source_type": "user_requirement",
                            "authority": "authoritative",
                            "checks": [
                                {
                                    "description": "Expired token test",
                                    "method": "test",
                                }
                            ],
                        }
                    ],
                },
                headers=auth_headers(token),
            )
            assert created.status_code == 201, created.text
            task_id = created.json()["id"]
            criterion_id = created.json()["criteria"][0]["id"]
            check_id = created.json()["criteria"][0]["checks"][0][
                "id"
            ]

            # Classify the criterion while proposed (approval
            # requires a policy-taxonomy requirement_class).
            classified = await client.post(
                f"/verification/tasks/{task_id}/checklist",
                json={
                    "criteria": [
                        {
                            "id": criterion_id,
                            "requirement_class": "behavior",
                        }
                    ]
                },
                headers=auth_headers(token),
            )
            assert classified.status_code == 200, classified.text

            # Freeze the criterion through the explicit approval
            # endpoint (ordinary upsert can no longer set approved).
            frozen = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/approve",
                json={"basis": "Reviewed against release checklist."},
                headers=auth_headers(token),
            )
            assert frozen.status_code == 200, frozen.text
            assert frozen.json()["criteria"][0]["status"] == "approved"

            # Editing the frozen criterion is rejected.
            edit = await client.post(
                f"/verification/tasks/{task_id}/checklist",
                json={
                    "criteria": [
                        {
                            "id": criterion_id,
                            "description": "Quietly rewritten",
                        }
                    ]
                },
                headers=auth_headers(token),
            )
            assert edit.status_code == 409, edit.text

            # Adding a check to the frozen criterion is rejected.
            add_check = await client.post(
                f"/verification/tasks/{task_id}/checklist",
                json={
                    "criteria": [
                        {
                            "id": criterion_id,
                            "checks": [
                                {
                                    "id": check_id,
                                    "description": "Sneaky edit",
                                }
                            ],
                        }
                    ]
                },
                headers=auth_headers(token),
            )
            assert add_check.status_code == 409, add_check.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_checklist_relationships_and_update():
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await client.post(
                "/verification/tasks",
                json={
                    "title": "Multi-check task",
                    "criteria": [
                        {
                            "description": "Reset flow works",
                            "source_type": "acceptance_criteria",
                            "authority": "authoritative",
                            "checks": [
                                {
                                    "description": "Valid token accepted",
                                    "method": "test",
                                },
                                {
                                    "description": "Used token rejected",
                                    "method": "test",
                                },
                            ],
                        }
                    ],
                },
                headers=auth_headers(token),
            )
            assert created.status_code == 201, created.text
            task_id = created.json()["id"]
            criterion_id = created.json()["criteria"][0]["id"]
            assert len(created.json()["criteria"][0]["checks"]) == 2

            # Append a third check to the still-proposed criterion.
            updated = await client.post(
                f"/verification/tasks/{task_id}/checklist",
                json={
                    "criteria": [
                        {
                            "id": criterion_id,
                            "checks": [
                                {
                                    "description": "Password updated",
                                    "method": "api_check",
                                    "expected_result": "password changed",
                                }
                            ],
                        }
                    ]
                },
                headers=auth_headers(token),
            )
            assert updated.status_code == 200, updated.text
            checks = updated.json()["criteria"][0]["checks"]
            assert len(checks) == 3
            assert {c["criterion_id"] for c in checks} == {
                criterion_id
            }

            # Detail retrieval preserves the relationships.
            detail = await client.get(
                f"/verification/tasks/{task_id}",
                headers=auth_headers(token),
            )
            assert detail.status_code == 200, detail.text
            assert len(detail.json()["criteria"][0]["checks"]) == 3
    finally:
        await delete_test_user(user.id)
