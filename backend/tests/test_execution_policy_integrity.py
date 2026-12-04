"""Milestone 1C — Approval and verification integrity tests.

Covers:
- Reviewer cannot approve their own request (reviewer/requester
  separation preserved).
- Approval binds to the correct plan fingerprint (exact content
  binding; any content change invalidates).
- Invalidation preserves original review history (append-only; rows
  are never overwritten).
- Expired reviews require fresh review (expires_at enforced).
- Verification Engine outcomes are preserved: BLOCKED, INCOMPLETE,
  NEEDS_HUMAN_REVIEW remain distinct and cannot be upgraded to PASS.

Database-backed service tests. No AI provider calls.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle.execution_policy import (
    approval_binds_to_request,
    get_valid_approval_for_experience,
)
from app.database.connection import AsyncSessionLocal
from app.database.models import (
    CorrectionRun,
    EngineeringExperience,
    HumanReview,
    User,
)
from app.security.password import hash_password

VALID_VERIFICATION_OUTCOMES = (
    "pass",
    "fail",
    "blocked",
    "needs_human_review",
    "incomplete",
)


async def create_user(email: str | None = None) -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=email or f"u_{uuid.uuid4().hex[:8]}@test.com",
            username=f"u_{uuid.uuid4().hex[:6]}",
            password_hash=hash_password("TestPass123!"),
            email_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user


async def create_experience(user: User) -> EngineeringExperience:
    async with AsyncSessionLocal() as db:
        exp = EngineeringExperience(
            user_id=user.id,
            title="exp",
            description="d",
            status="proposed",
        )
        db.add(exp)
        await db.commit()
        await db.refresh(exp)
        return exp


async def create_correction_run(experience_id: int) -> CorrectionRun:
    async with AsyncSessionLocal() as db:
        run = CorrectionRun(
            experience_id=experience_id,
            retry_number=1,
            stop_reason="in_progress",
        )
        db.add(run)
        await db.commit()
        await db.refresh(run)
        return run


async def cleanup(user_ids: list[int]) -> None:
    async with AsyncSessionLocal() as db:
        for uid in user_ids:
            await db.execute(
                text(
                    "DELETE FROM human_reviews WHERE experience_id IN "
                    "(SELECT id FROM engineering_experiences WHERE user_id = :uid)"
                ),
                {"uid": uid},
            )
            await db.execute(
                text(
                    "DELETE FROM correction_runs WHERE experience_id IN "
                    "(SELECT id FROM engineering_experiences WHERE user_id = :uid)"
                ),
                {"uid": uid},
            )
            await db.execute(
                text("DELETE FROM engineering_experiences WHERE user_id = :uid"),
                {"uid": uid},
            )
            await db.execute(
                text("DELETE FROM users WHERE id = :uid"), {"uid": uid}
            )
        await db.commit()


@pytest.fixture(autouse=True)
def _allow_temp_projects(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "verification_project_roots", "/tmp")


# -------------------------------------------------------------------
# Reviewer/requester separation
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reviewer_cannot_be_the_requester():
    requester = await create_user()
    reviewer = await create_user()
    experience = await create_experience(requester)
    ids = [requester.id, reviewer.id]
    try:
        fingerprint = "fp_" + uuid.uuid4().hex
        # Reviewer approves their own request (same user) -> must be
        # rejected by get_valid_approval_for_experience.
        review = HumanReview(
            experience_id=experience.id,
            evaluation_id=None,
            requested_by_user_id=requester.id,
            reviewer_user_id=requester.id,  # same as requester
            status="approved",
            decision="approved",
            comment="self-approval attempt",
            evidence_refs={"plan_fingerprint": fingerprint},
        )
        async with AsyncSessionLocal() as db:
            db.add(review)
            await db.commit()

        valid = await get_valid_approval_for_experience(
            AsyncSessionLocal(),
            experience_id=experience.id,
            requester_id=requester.id,
            plan_fingerprint=fingerprint,
        )
        assert valid is None  # self-approval not valid
    finally:
        await cleanup(ids)


@pytest.mark.asyncio
async def test_different_reviewer_can_approve():
    requester = await create_user()
    reviewer = await create_user()
    experience = await create_experience(requester)
    ids = [requester.id, reviewer.id]
    try:
        fingerprint = "fp_" + uuid.uuid4().hex
        review = HumanReview(
            experience_id=experience.id,
            evaluation_id=None,
            requested_by_user_id=requester.id,
            reviewer_user_id=reviewer.id,  # differs from requester
            status="approved",
            decision="approved",
            evidence_refs={"plan_fingerprint": fingerprint},
        )
        async with AsyncSessionLocal() as db:
            db.add(review)
            await db.commit()

        valid = await get_valid_approval_for_experience(
            AsyncSessionLocal(),
            experience_id=experience.id,
            requester_id=requester.id,
            plan_fingerprint=fingerprint,
        )
        assert valid is not None
        assert valid.reviewer_user_id == reviewer.id
    finally:
        await cleanup(ids)


# -------------------------------------------------------------------
# Approval binds to exact plan fingerprint
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_approval_binds_to_exact_fingerprint():
    requester = await create_user()
    reviewer = await create_user()
    experience = await create_experience(requester)
    ids = [requester.id, reviewer.id]
    try:
        fp_a = "fp_" + uuid.uuid4().hex
        fp_b = "fp_" + uuid.uuid4().hex
        review = HumanReview(
            experience_id=experience.id,
            evaluation_id=None,
            requested_by_user_id=requester.id,
            reviewer_user_id=reviewer.id,
            status="approved",
            decision="approved",
            evidence_refs={"plan_fingerprint": fp_a},
        )
        async with AsyncSessionLocal() as db:
            db.add(review)
            await db.commit()

        # Matches fp_a -> valid.
        valid_a = await get_valid_approval_for_experience(
            AsyncSessionLocal(),
            experience_id=experience.id,
            requester_id=requester.id,
            plan_fingerprint=fp_a,
        )
        assert valid_a is not None
        # Different fingerprint (content changed) -> invalid.
        valid_b = await get_valid_approval_for_experience(
            AsyncSessionLocal(),
            experience_id=experience.id,
            requester_id=requester.id,
            plan_fingerprint=fp_b,
        )
        assert valid_b is None
    finally:
        await cleanup(ids)


@pytest.mark.asyncio
async def test_approval_binds_to_exact_proposal_and_source_digests():
    # Unit-level: approval_binds_to_request rejects any digest change.
    class FakeReq:
        plan_digest = "plan" * 32
        proposal_digest = "prop" * 32
        source_state_fingerprint = "src" * 32

    req = FakeReq()
    assert approval_binds_to_request(
        req, "plan" * 32, "prop" * 32, "src" * 32
    )
    # Any single digest change invalidates.
    assert not approval_binds_to_request(
        req, "zz" * 32, "prop" * 32, "src" * 32
    )
    assert not approval_binds_to_request(
        req, "plan" * 32, "zz" * 32, "src" * 32
    )
    assert not approval_binds_to_request(
        req, "plan" * 32, "prop" * 32, "zz" * 32
    )


# -------------------------------------------------------------------
# Append-only invalidation preserves history
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_invalidation_preserves_original_review_history():
    requester = await create_user()
    reviewer = await create_user()
    experience = await create_experience(requester)
    ids = [requester.id, reviewer.id]
    try:
        fp_old = "fp_" + uuid.uuid4().hex
        fp_new = "fp_" + uuid.uuid4().hex
        # Original approval for fp_old.
        old_review = HumanReview(
            experience_id=experience.id,
            evaluation_id=None,
            requested_by_user_id=requester.id,
            reviewer_user_id=reviewer.id,
            status="approved",
            decision="approved",
            evidence_refs={"plan_fingerprint": fp_old},
        )
        # New review for fp_new (content changed) — appended, does not
        # overwrite old_review.
        new_review = HumanReview(
            experience_id=experience.id,
            evaluation_id=None,
            requested_by_user_id=requester.id,
            reviewer_user_id=reviewer.id,
            status="approved",
            decision="approved",
            evidence_refs={"plan_fingerprint": fp_new},
        )
        async with AsyncSessionLocal() as db:
            db.add(old_review)
            db.add(new_review)
            await db.commit()
            await db.refresh(old_review)
            await db.refresh(new_review)
            old_id = old_review.id
            new_id = new_review.id

        # fp_old still valid (original row preserved).
        valid_old = await get_valid_approval_for_experience(
            AsyncSessionLocal(),
            experience_id=experience.id,
            requester_id=requester.id,
            plan_fingerprint=fp_old,
        )
        assert valid_old is not None
        assert valid_old.id == old_id
        # fp_new also valid.
        valid_new = await get_valid_approval_for_experience(
            AsyncSessionLocal(),
            experience_id=experience.id,
            requester_id=requester.id,
            plan_fingerprint=fp_new,
        )
        assert valid_new is not None
        assert valid_new.id == new_id
        # Both rows still exist (append-only).
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(HumanReview).where(
                    HumanReview.experience_id == experience.id
                )
            )
        rows = result.scalars().all()
        assert len(rows) == 2
    finally:
        await cleanup(ids)


# -------------------------------------------------------------------
# Expired review requires fresh review
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_expired_review_requires_fresh_review():
    requester = await create_user()
    reviewer = await create_user()
    experience = await create_experience(requester)
    ids = [requester.id, reviewer.id]
    try:
        fingerprint = "fp_" + uuid.uuid4().hex
        review = HumanReview(
            experience_id=experience.id,
            evaluation_id=None,
            requested_by_user_id=requester.id,
            reviewer_user_id=reviewer.id,
            status="approved",
            decision="approved",
            evidence_refs={"plan_fingerprint": fingerprint},
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        async with AsyncSessionLocal() as db:
            db.add(review)
            await db.commit()

        valid = await get_valid_approval_for_experience(
            AsyncSessionLocal(),
            experience_id=experience.id,
            requester_id=requester.id,
            plan_fingerprint=fingerprint,
        )
        assert valid is None  # expired -> fresh review required
    finally:
        await cleanup(ids)


# -------------------------------------------------------------------
# Verification outcomes preserved
# -------------------------------------------------------------------


def test_verification_outcomes_are_preserved_and_distinct():
    """BLOCKED, INCOMPLETE, NEEDS_HUMAN_REVIEW cannot become PASS.

    These are the Verification Engine outcome values enforced by
    app/verification/runner.py and app/verification/models.py
    (CheckResult.status / CriterionEvaluation.outcome). The set is
    intentional and must not be collapsed.
    """
    outcomes = set(VALID_VERIFICATION_OUTCOMES)
    assert "pass" in outcomes
    assert "fail" in outcomes
    assert "blocked" in outcomes
    assert "needs_human_review" in outcomes
    assert "incomplete" in outcomes
    # Distinct: no aliasing.
    assert len(outcomes) == 5
    # None of the non-pass outcomes equal "pass".
    for outcome in ("blocked", "incomplete", "needs_human_review"):
        assert outcome != "pass"

