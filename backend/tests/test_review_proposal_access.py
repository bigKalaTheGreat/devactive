"""Proposal retrieval authorization tests; no database connection."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.ai.lifecycle.reviews import review_service
from app.api.routes.reviews import get_review_proposal

ORIGINAL_CONTENT = "ORIGINAL_PRIVATE_CONTENT"
PROPOSED_CONTENT = "PROPOSED_PRIVATE_CONTENT"
FINGERPRINTS = {
    "plan_digest": "a" * 64,
    "proposal_digest": "b" * 64,
    "source_state_fingerprint": "c" * 64,
}


class FakeResult:
    def __init__(self, row):
        self.row = row

    def one_or_none(self):
        return self.row


class FakeSession:
    def __init__(self, review, experience):
        self.review = review
        self.experience = experience
        self.commit = AsyncMock()
        self.refresh = AsyncMock()

    async def execute(self, _statement):
        if self.review is None:
            return FakeResult(None)
        return FakeResult((self.review, self.experience))


def make_review(
    *,
    requester_id: int = 1,
    reviewer_id: int | None = None,
    status: str = "pending",
):
    proposal = {
        "files": [
            {
                "path": "private.py",
                "original_content": ORIGINAL_CONTENT,
                "proposed_content": PROPOSED_CONTENT,
            }
        ]
    }
    return SimpleNamespace(
        id=42,
        requested_by_user_id=requester_id,
        reviewer_user_id=reviewer_id,
        status=status,
        decision=None if status == "pending" else status,
        decided_at=None if status == "pending" else datetime.now(timezone.utc),
        comment=None,
        evidence_refs={
            "review_type": "execution_proposal",
            **FINGERPRINTS,
            "proposal": proposal,
        },
    )


async def fetch_proposal(review, *, caller_id: int, owner_id: int = 1):
    db = FakeSession(review, SimpleNamespace(user_id=owner_id))
    return await get_review_proposal(
        review_id=42,
        current_user=SimpleNamespace(id=caller_id),
        db=db,
    )


@pytest.mark.asyncio
async def test_owner_and_pending_reviewer_can_retrieve_proposal():
    review = make_review()

    owner_result = await fetch_proposal(review, caller_id=1)
    assert owner_result["proposal"]["files"][0]["original_content"] == (
        ORIGINAL_CONTENT
    )

    # The established pending queue makes every authenticated
    # non-requester eligible to review a pending item.
    reviewer_result = await fetch_proposal(review, caller_id=2)
    assert reviewer_result["proposal"]["files"][0]["proposed_content"] == (
        PROPOSED_CONTENT
    )


@pytest.mark.asyncio
async def test_approval_workflow_and_recorded_reviewer_keep_access():
    review = make_review()
    db = FakeSession(review, SimpleNamespace(user_id=1))

    decided = await review_service.decide_review(
        db,
        review=review,
        reviewer_id=2,
        decision="approved",
        plan_digest=FINGERPRINTS["plan_digest"],
        proposal_digest=FINGERPRINTS["proposal_digest"],
        source_state_fingerprint=FINGERPRINTS[
            "source_state_fingerprint"
        ],
    )
    assert decided.status == "approved"
    assert decided.reviewer_user_id == 2
    db.commit.assert_awaited_once()

    for caller_id in (1, 2):
        result = await get_review_proposal(
            review_id=42,
            current_user=SimpleNamespace(id=caller_id),
            db=db,
        )
        assert result["proposal"]["files"][0]["proposed_content"] == (
            PROPOSED_CONTENT
        )


@pytest.mark.asyncio
async def test_unrelated_users_cannot_read_decided_proposal_or_infer_existence():
    review = make_review(
        reviewer_id=2,
        status="approved",
    )
    db = FakeSession(review, SimpleNamespace(user_id=1))

    denied = await get_review_proposal(
        review_id=42,
        current_user=SimpleNamespace(id=3),
        db=db,
    )
    missing = await get_review_proposal(
        review_id=1000,
        current_user=SimpleNamespace(id=3),
        db=FakeSession(None, None),
    )

    assert denied["status"] == missing["status"] == "not_found"
    assert denied["proposal"] is None
    assert missing["proposal"] is None
    assert ORIGINAL_CONTENT not in str(denied)
    assert PROPOSED_CONTENT not in str(denied)


@pytest.mark.asyncio
async def test_unrelated_non_reviewer_cannot_read_decided_proposal():
    review = make_review(
        reviewer_id=2,
        status="rejected",
    )
    result = await fetch_proposal(review, caller_id=3, owner_id=1)

    assert result["proposal"] is None
    assert ORIGINAL_CONTENT not in str(result)
    assert PROPOSED_CONTENT not in str(result)


@pytest.mark.asyncio
async def test_unknown_review_state_never_exposes_proposal_to_owner():
    review = make_review(status="cancelled")
    result = await fetch_proposal(review, caller_id=1)

    assert result["proposal"] is None
    assert ORIGINAL_CONTENT not in str(result)
    assert PROPOSED_CONTENT not in str(result)
