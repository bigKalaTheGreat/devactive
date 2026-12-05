"""Approval consumption tests using an isolated fake async session."""

from __future__ import annotations

import asyncio
import hashlib
from types import SimpleNamespace

import pytest

from app.ai.lifecycle import execution_requests
from app.ai.lifecycle.execution_policy import (
    REQUEST_INVALIDATED,
)
from app.ai.lifecycle.execution_protocol import (
    normalize_proposal_operations,
    operations_from_correction_plan,
)
from app.ai.lifecycle.review_proposal import (
    compute_plan_digest,
    compute_proposal_digest,
    compute_source_state_fingerprint,
)
from app.ai.lifecycle.reviews import review_service
from app.core.config import settings
from app.database.models import (
    CorrectionRun,
    Device,
    EngineeringExperience,
    ExperienceAttempt,
    ExecutionProtocolRequest,
    HumanReview,
    ManagedProject,
    ReviewInvalidation,
    TaskDelivery,
)

USER_ID = 101
TASK_ID = 201
RUN_ID = 301
REVIEW_ID = 401
FRESH_REVIEW_ID = 402
DEVICE_ID = 501
PROJECT_ID = 601
DELIVERY_ID = 701
VERIFICATION_TASK_ID = 801
CRITERIA_SNAPSHOT = {
    "task_id": VERIFICATION_TASK_ID,
    "criteria": [{"id": 1, "description": "focused criterion"}],
}


class FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class FakeResult:
    def __init__(self, value=None, rows=()):
        self._value = value
        self._rows = list(rows)

    def scalar_one_or_none(self):
        return self._value

    def one_or_none(self):
        return self._value

    def scalars(self):
        return FakeScalars(self._rows)


class FakeState:
    def __init__(self, *, run_id=RUN_ID, review_run_id=None):
        source_hash = hashlib.sha256(b"original").hexdigest()
        plan = {
            "structured_steps": [
                {
                    "order": 0,
                    "target": "src/example.py",
                    "modification_type": "replace",
                    "source_content_hash": source_hash,
                    "proposed_content": "revised",
                }
            ]
        }
        operations = operations_from_correction_plan(plan)
        proposal = {
            "operations": operations,
            "verification_criteria_snapshot": CRITERIA_SNAPSHOT,
        }
        normalized, source_hashes, _ = normalize_proposal_operations(
            proposal
        )
        self.plan = plan
        self.proposal = proposal
        self.plan_digest = compute_plan_digest(plan)
        self.proposal_digest = compute_proposal_digest(proposal)
        self.source_state_fingerprint = compute_source_state_fingerprint(
            source_hashes
        )
        self.experience = SimpleNamespace(
            id=TASK_ID,
            user_id=USER_ID,
            verification_task_id=VERIFICATION_TASK_ID,
            evidence={
                "execution_mode": "device",
                "managed_project_id": PROJECT_ID,
            },
            attempts_count=0,
        )
        self.run = SimpleNamespace(
            id=run_id,
            experience_id=TASK_ID,
            stop_reason="approval_required",
            correction_attempt_id=None,
            correction_plan=plan,
            retry_number=1,
        )
        self.delivery = SimpleNamespace(
            id=DELIVERY_ID,
            experience_id=TASK_ID,
            user_id=USER_ID,
            status="delivered",
            managed_project_id=PROJECT_ID,
            device_id=DEVICE_ID,
        )
        self.project = SimpleNamespace(
            id=PROJECT_ID,
            user_id=USER_ID,
            device_id=DEVICE_ID,
            status="authorized",
        )
        self.device = SimpleNamespace(
            id=DEVICE_ID,
            user_id=USER_ID,
            status="active",
        )
        self.reviews = {}
        self.requests = []
        self.attempts = {}
        self.attempt_locks = {}
        self.next_attempt_id = 901
        self.invalidated_review_ids = set()
        self.run_lock = asyncio.Lock()
        self.add_review(
            REVIEW_ID,
            status="approved",
            reviewer_id=202,
            correction_run_id=(
                review_run_id if review_run_id is not None else run_id
            ),
        )

    def add_review(
        self,
        review_id,
        *,
        status,
        reviewer_id,
        correction_run_id,
    ):
        review = SimpleNamespace(
            id=review_id,
            experience_id=TASK_ID,
            requested_by_user_id=USER_ID,
            reviewer_user_id=reviewer_id,
            status=status,
            decision=status if status != "pending" else None,
            expires_at=None,
            evidence_refs={
                "review_type": "execution_proposal",
                "correction_run_id": correction_run_id,
                "plan_digest": self.plan_digest,
                "proposal_digest": self.proposal_digest,
                "source_state_fingerprint": self.source_state_fingerprint,
                "proposal": self.proposal,
            },
        )
        self.reviews[review_id] = review
        return review


class FakeSession:
    def __init__(
        self,
        state,
        *,
        task_id=TASK_ID,
        run_id=RUN_ID,
        review_id=REVIEW_ID,
        user_id=USER_ID,
        delivery_id=DELIVERY_ID,
        lookup_request_id=None,
    ):
        self.state = state
        self.task_id = task_id
        self.run_id = run_id
        self.review_id = review_id
        self.user_id = user_id
        self.delivery_id = delivery_id
        self.lookup_request_id = lookup_request_id
        self.pending_requests = []
        self.pending_attempts = {}
        self._run_lock_held = False
        self._attempt_locks_held = {}
        self._in_transaction = False

    async def get(self, model, identity, **kwargs):
        if model is not ExperienceAttempt:
            raise AssertionError(f"Unexpected model lookup: {model!r}")

        attempt = self.pending_attempts.get(identity)
        if attempt is None:
            attempt = self.state.attempts.get(identity)
        if attempt is None:
            return None

        if (
            kwargs.get("with_for_update")
            and identity not in self._attempt_locks_held
        ):
            lock = self.state.attempt_locks.setdefault(
                identity, asyncio.Lock()
            )
            await lock.acquire()
            self._attempt_locks_held[identity] = lock
        return attempt

    async def execute(self, statement):
        self._in_transaction = True
        entity = statement.column_descriptions[0].get("entity")
        if entity is EngineeringExperience:
            row = self.state.experience
            if row.id != self.task_id or row.user_id != self.user_id:
                row = None
            return FakeResult(row)
        if entity is CorrectionRun:
            row = self.state.run
            if row.id == self.run_id and row.experience_id == self.task_id:
                assert statement._for_update_arg is not None
                await self.state.run_lock.acquire()
                self._run_lock_held = True
            else:
                row = None
            return FakeResult(row)
        if entity is HumanReview:
            row = self.state.reviews.get(self.review_id)
            if row is not None and row.experience_id != self.task_id:
                row = None
            return FakeResult(row)
        if entity is TaskDelivery:
            row = self.state.delivery
            if (
                row.id != self.delivery_id
                or row.experience_id != self.task_id
                or row.user_id != self.user_id
                or row.status != "delivered"
            ):
                row = None
            return FakeResult(row)
        if entity is ExecutionProtocolRequest:
            if self.lookup_request_id is not None:
                row = next(
                    (
                        item
                        for item in self.state.requests
                        if item.request_id == self.lookup_request_id
                        and item.user_id == self.user_id
                        and item.correction_run_id == self.run_id
                    ),
                    None,
                )
                return FakeResult(row)
            rows = [
                item
                for item in self.state.requests
                if item.correction_run_id == self.run_id
            ]
            return FakeResult(rows=rows)
        if entity is ManagedProject:
            return FakeResult(self.state.project)
        if entity is Device:
            return FakeResult(self.state.device)
        if entity is ReviewInvalidation:
            value = (
                self.review_id
                if self.review_id in self.state.invalidated_review_ids
                else None
            )
            return FakeResult(value)
        raise AssertionError(f"Unexpected query entity: {entity!r}")

    async def scalar(self, _statement):
        return any(
            item.correction_run_id == self.run_id
            and item.state in execution_requests.ACTIVE_REQUEST_STATES
            for item in self.state.requests
        )

    def add(self, row):
        if isinstance(row, ExecutionProtocolRequest):
            self.pending_requests.append(row)
        elif isinstance(row, ExperienceAttempt):
            self.pending_attempts[row.id] = row
            self.state.attempt_locks.setdefault(
                row.id, asyncio.Lock()
            )
        else:
            raise AssertionError(f"Unexpected added row: {type(row)!r}")

    async def flush(self):
        return None

    async def commit(self):
        self.state.attempts.update(self.pending_attempts)
        self.pending_attempts.clear()
        self.state.requests.extend(self.pending_requests)
        self.pending_requests.clear()
        self._in_transaction = False
        self._release_locks()

    async def refresh(self, _row):
        return None

    async def rollback(self):
        self.pending_requests.clear()
        self.pending_attempts.clear()
        self._in_transaction = False
        self._release_locks()

    def in_transaction(self):
        return self._in_transaction

    def _release_locks(self):
        if self._run_lock_held:
            self.state.run_lock.release()
            self._run_lock_held = False
        for lock in self._attempt_locks_held.values():
            lock.release()
        self._attempt_locks_held.clear()


@pytest.fixture
def issue_dependencies(monkeypatch):
    async def reserve_attempt(db, *, experience, correction_run, request_id):
        assert experience.id == correction_run.experience_id
        assert request_id
        attempt_id = db.state.next_attempt_id
        db.state.next_attempt_id += 1
        attempt = ExperienceAttempt(
            id=attempt_id,
            experience_id=experience.id,
            attempt_number=attempt_id - 900,
            outcome="attempted",
            attempt_kind="correction",
            started_at=None,
            finished_at=None,
            evidence={
                "execution_request_id": request_id,
                "request_state": "issued",
            },
        )
        db.add(attempt)
        return attempt

    async def criteria_snapshot(_db, *, experience):
        assert experience.id == TASK_ID
        return CRITERIA_SNAPSHOT

    monkeypatch.setattr(
        execution_requests.correction_controller,
        "reserve_device_attempt",
        reserve_attempt,
    )
    monkeypatch.setattr(
        execution_requests.proposal_review_service,
        "_verification_criteria_snapshot",
        criteria_snapshot,
    )
    monkeypatch.setattr(settings, "agent_correction_budget_seconds", 60)


async def issue(state, *, review_id=REVIEW_ID, task_id=TASK_ID, run_id=RUN_ID):
    return await execution_requests.issue_request(
        FakeSession(
            state,
            task_id=task_id,
            run_id=run_id,
            review_id=review_id,
        ),
        user_id=USER_ID,
        task_id=task_id,
        correction_run_id=run_id,
        review_id=review_id,
        delivery_id=DELIVERY_ID,
    )


def assert_request_binding(request, *, review_id):
    assert request.review_id == review_id
    assert request.correction_run_id == RUN_ID
    assert request.user_id == USER_ID
    assert request.reviewer_user_id == 202
    assert request.device_id == DEVICE_ID
    assert request.managed_project_id == PROJECT_ID
    assert request.delivery_id == DELIVERY_ID
    assert request.plan_digest
    assert request.proposal_digest
    assert request.source_state_fingerprint


@pytest.mark.asyncio
async def test_approved_review_authorizes_its_first_bound_request(
    issue_dependencies,
):
    state = FakeState()

    request = await issue(state)

    assert request.review_id == REVIEW_ID
    assert_request_binding(request, review_id=REVIEW_ID)
    assert len(state.requests) == 1


@pytest.mark.asyncio
async def test_invalidated_request_consumes_approval_and_rejects_reuse(
    issue_dependencies,
):
    state = FakeState()
    request = await issue(state)
    invalidated = await execution_requests.invalidate_request(
        FakeSession(
            state,
            lookup_request_id=request.request_id,
        ),
        user_id=USER_ID,
        task_id=TASK_ID,
        request_id=request.request_id,
        reason="Owner revoked the request.",
    )

    assert invalidated.state == REQUEST_INVALIDATED
    assert state.invalidated_review_ids == set()
    attempt = state.attempts[request.execution_attempt_id]
    assert attempt.evidence["request_state"] == REQUEST_INVALIDATED
    assert attempt.finished_at is not None
    assert (
        await FakeSession(state).get(
            ExperienceAttempt, request.execution_attempt_id + 1
        )
        is None
    )
    with pytest.raises(execution_requests.ExecutionRequestConflict):
        await issue(state)
    assert len(state.requests) == 1


@pytest.mark.asyncio
async def test_fresh_human_approval_allows_bound_replacement_request(
    issue_dependencies,
):
    state = FakeState()
    first = await issue(state)
    await execution_requests.invalidate_request(
        FakeSession(state, lookup_request_id=first.request_id),
        user_id=USER_ID,
        task_id=TASK_ID,
        request_id=first.request_id,
        reason="Owner revoked the request.",
    )
    fresh_review = state.add_review(
        FRESH_REVIEW_ID,
        status="pending",
        reviewer_id=None,
        correction_run_id=RUN_ID,
    )
    await review_service.decide_review(
        FakeSession(
            state,
            review_id=FRESH_REVIEW_ID,
        ),
        review=fresh_review,
        reviewer_id=203,
        decision="approved",
        plan_digest=state.plan_digest,
        proposal_digest=state.proposal_digest,
        source_state_fingerprint=state.source_state_fingerprint,
    )

    replacement = await issue(state, review_id=FRESH_REVIEW_ID)

    assert replacement.review_id == FRESH_REVIEW_ID
    assert replacement.correction_run_id == RUN_ID
    assert replacement.reviewer_user_id == 203
    assert replacement.user_id == USER_ID
    assert replacement.device_id == DEVICE_ID
    assert replacement.managed_project_id == PROJECT_ID
    assert replacement.delivery_id == DELIVERY_ID
    assert replacement.execution_attempt_id != first.execution_attempt_id
    assert len(state.requests) == 2


@pytest.mark.asyncio
async def test_approval_bound_to_another_run_is_rejected(issue_dependencies):
    state = FakeState(run_id=RUN_ID + 1, review_run_id=RUN_ID)

    with pytest.raises(execution_requests.ExecutionRequestForbidden):
        await issue(state, run_id=RUN_ID + 1)


@pytest.mark.asyncio
async def test_approval_cannot_be_used_for_another_task(issue_dependencies):
    state = FakeState()

    with pytest.raises(execution_requests.ExecutionRequestNotFound):
        await issue(state, task_id=TASK_ID + 1)


@pytest.mark.asyncio
async def test_repeated_issuance_cannot_bypass_consumed_approval(
    issue_dependencies,
):
    state = FakeState()
    request = await issue(state)
    await execution_requests.invalidate_request(
        FakeSession(state, lookup_request_id=request.request_id),
        user_id=USER_ID,
        task_id=TASK_ID,
        request_id=request.request_id,
        reason="Owner revoked the request.",
    )

    for _ in range(2):
        with pytest.raises(execution_requests.ExecutionRequestConflict):
            await issue(state)
    assert len(state.requests) == 1


@pytest.mark.asyncio
async def test_concurrent_issuance_cannot_consume_same_approval_twice(
    issue_dependencies,
):
    state = FakeState()
    outcomes = await asyncio.gather(
        issue(state),
        issue(state),
        return_exceptions=True,
    )

    successful = [
        outcome
        for outcome in outcomes
        if isinstance(outcome, ExecutionProtocolRequest)
    ]
    rejected = [
        outcome
        for outcome in outcomes
        if isinstance(
            outcome,
            execution_requests.ExecutionRequestConflict,
        )
    ]
    assert len(successful) == 1
    assert len(rejected) == 1
    assert len(state.requests) == 1
    assert_request_binding(successful[0], review_id=REVIEW_ID)
