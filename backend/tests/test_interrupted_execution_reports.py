import asyncio
import hashlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.ai.lifecycle import execution_requests
from app.ai.lifecycle.execution_policy import (
    REQUEST_EXECUTING,
    REQUEST_INTERRUPTED,
    REQUEST_ISSUED,
    REQUEST_REPORT_RECEIVED,
)
from app.ai.lifecycle.execution_protocol import request_digest
from app.database.models import (
    CorrectionRun,
    Device,
    ExecutionProtocolReport,
    ExecutionProtocolRequest,
    ExperienceAttempt,
    ManagedProject,
    TaskDelivery,
)


class FakeResult:
    def __init__(self, value=None, *, values=None):
        self.value = value
        self.values = values if values is not None else (
            [] if value is None else [value]
        )

    def scalar_one_or_none(self):
        return self.value

    def scalars(self):
        return self

    def all(self):
        return list(self.values)


class FakeSession:
    def __init__(self, state):
        self.state = state
        self._transaction = False
        self._request_lock_held = False

    async def execute(self, statement):
        entity = statement.column_descriptions[0]["entity"]
        if entity is ExecutionProtocolRequest:
            if (
                statement._for_update_arg is not None
                and not self._request_lock_held
            ):
                await self.state.request_lock.acquire()
                self._request_lock_held = True
            self._transaction = True
            return FakeResult(self.state.request)
        if entity is Device:
            return FakeResult(self.state.device)
        if entity is ManagedProject:
            return FakeResult(self.state.project)
        if entity is TaskDelivery:
            return FakeResult(self.state.delivery)
        if entity is CorrectionRun:
            return FakeResult(self.state.run)
        if entity is ExperienceAttempt:
            return FakeResult(self.state.attempt)
        if entity is ExecutionProtocolReport:
            report = self.state.reports[0] if self.state.reports else None
            return FakeResult(report)
        raise AssertionError(f"Unexpected query entity: {entity}")

    async def get(self, model, identity, **kwargs):
        if model is ExperienceAttempt:
            return self.state.attempt
        raise AssertionError(f"Unexpected model lookup: {model}")

    def add(self, value):
        if isinstance(value, ExecutionProtocolReport):
            value.id = len(self.state.reports) + 1
            self.state.reports.append(value)
        else:
            raise AssertionError(f"Unexpected added record: {value}")

    async def flush(self):
        return None

    async def commit(self):
        self._transaction = False
        if self._request_lock_held:
            self.state.request_lock.release()
            self._request_lock_held = False

    async def rollback(self):
        self._transaction = False
        if self._request_lock_held:
            self.state.request_lock.release()
            self._request_lock_held = False

    async def refresh(self, value):
        return None

    def in_transaction(self):
        return self._transaction


def _lifecycle_state(request_state=REQUEST_EXECUTING):
    now = datetime.now(timezone.utc)
    source = "before"
    proposed = "after"
    source_hash = hashlib.sha256(source.encode()).hexdigest()
    proposed_hash = hashlib.sha256(proposed.encode()).hexdigest()
    operations = [
        {
            "order": 0,
            "op": "replace",
            "target": "src/change.py",
            "source_hash": source_hash,
            "proposed_hash": proposed_hash,
            "proposed_content": proposed,
            "mode": 0o644,
        }
    ]
    request = SimpleNamespace(
        id=11,
        request_id="request-1",
        nonce="01" * 24,
        correction_run_id=3,
        execution_attempt_id=4,
        user_id=1,
        device_id=6,
        managed_project_id=7,
        delivery_id=8,
        review_id=9,
        reviewer_user_id=2,
        plan_digest="a" * 64,
        proposal_digest="b" * 64,
        source_state_fingerprint="c" * 64,
        request_digest="placeholder",
        operations=operations,
        target_paths=["src/change.py"],
        allowed_operation_types=["replace"],
        source_hashes={"src/change.py": source_hash},
        proposed_hashes={"src/change.py": proposed_hash},
        verification_criteria_snapshot={},
        created_at=now - timedelta(minutes=5),
        expires_at=now + timedelta(hours=12),
        execution_budget_seconds=60,
        publish_disabled=True,
        state=request_state,
        is_executed=True,
        executed_at=now - timedelta(minutes=1),
        invalidated_at=None,
        terminal_reason=None,
    )
    request.request_digest = request_digest(
        execution_requests._request_contract(request)
    )
    attempt = SimpleNamespace(
        id=4,
        experience_id=1,
        attempt_kind="correction",
        outcome="attempted",
        evidence={"execution_request_id": request.request_id},
        started_at=now - timedelta(minutes=1),
        finished_at=None,
    )
    state = SimpleNamespace(
        request=request,
        attempt=attempt,
        device=SimpleNamespace(id=6, user_id=1, status="active"),
        project=SimpleNamespace(
            id=7, user_id=1, device_id=6, status="authorized"
        ),
        delivery=SimpleNamespace(
            id=8,
            experience_id=1,
            user_id=1,
            device_id=6,
            managed_project_id=7,
            status="delivered",
        ),
        run=SimpleNamespace(
            id=3,
            experience_id=1,
            stop_reason="approval_required",
            correction_attempt_id=None,
        ),
        reports=[],
        request_lock=asyncio.Lock(),
    )
    return state


def _report_payload(request, *, idempotency_key="f" * 32):
    operation = request.operations[0]
    return {
        "nonce": request.nonce,
        "execution_attempt_id": request.execution_attempt_id,
        "managed_project_id": request.managed_project_id,
        "plan_digest": request.plan_digest,
        "proposal_digest": request.proposal_digest,
        "idempotency_key": idempotency_key,
        "operation_results": [
            {
                "order": operation["order"],
                "op": operation["op"],
                "target": operation["target"],
                "ok": True,
                "before_hash": operation["source_hash"],
                "after_hash": operation["proposed_hash"],
            }
        ],
        "state": "completed",
    }


def _allow_test_review(monkeypatch):
    async def allow_review(db, *, request):
        return SimpleNamespace(id=request.review_id)

    monkeypatch.setattr(execution_requests, "_load_review", allow_review)


@pytest.mark.asyncio
async def test_revoking_executing_request_interrupts_request_and_reconciles_attempt():
    state = _lifecycle_state()
    db = FakeSession(state)
    started_at = state.attempt.started_at

    request = await execution_requests.invalidate_request(
        db,
        user_id=state.request.user_id,
        task_id=state.delivery.experience_id,
        request_id=state.request.request_id,
        reason="Owner revoked execution.",
    )

    assert request.state == REQUEST_INTERRUPTED
    assert request.is_executed is True
    assert state.attempt.started_at == started_at
    assert state.attempt.finished_at == request.invalidated_at
    assert state.attempt.outcome == "attempted"
    assert state.attempt.evidence["request_state"] == REQUEST_INTERRUPTED
    assert (
        state.attempt.evidence["execution_outcome"]
        == "unknown_after_interruption"
    )


@pytest.mark.asyncio
async def test_late_report_is_recorded_as_claim_without_reopening_request(
    monkeypatch,
):
    _allow_test_review(monkeypatch)
    state = _lifecycle_state(REQUEST_INTERRUPTED)
    state.request.invalidated_at = datetime.now(timezone.utc)
    state.attempt.finished_at = state.request.invalidated_at
    state.attempt.evidence.update(
        {
            "request_state": REQUEST_INTERRUPTED,
            "execution_outcome": "unknown_after_interruption",
        }
    )

    report, created = await execution_requests.receive_report(
        FakeSession(state),
        device=state.device,
        request_id=state.request.request_id,
        payload=_report_payload(state.request),
    )

    assert created is True
    assert report.state == "completed"
    assert state.request.state == REQUEST_INTERRUPTED
    assert state.attempt.outcome == "attempted"
    assert state.attempt.evidence["request_state"] == REQUEST_INTERRUPTED
    assert state.attempt.evidence[
        "device_report_claim_received_after_interruption"
    ] is True
    assert state.attempt.evidence["device_report_claim_state"] == "completed"


@pytest.mark.asyncio
async def test_late_report_cannot_restart_interrupted_request(monkeypatch):
    _allow_test_review(monkeypatch)
    state = _lifecycle_state(REQUEST_INTERRUPTED)
    state.request.invalidated_at = datetime.now(timezone.utc)
    db = FakeSession(state)

    with pytest.raises(execution_requests.ExecutionRequestConflict):
        await execution_requests.start_request(
            db, device=state.device, request_id=state.request.request_id
        )

    assert state.request.state == REQUEST_INTERRUPTED
    assert state.request.is_executed is True


@pytest.mark.asyncio
async def test_expired_interrupted_request_stays_interrupted_without_late_report(
    monkeypatch,
):
    _allow_test_review(monkeypatch)
    state = _lifecycle_state(REQUEST_INTERRUPTED)
    invalidated_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    state.request.invalidated_at = invalidated_at
    state.request.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    state.attempt.finished_at = invalidated_at
    original_evidence = dict(state.attempt.evidence)

    with pytest.raises(execution_requests.ExecutionRequestExpired):
        await execution_requests.receive_report(
            FakeSession(state),
            device=state.device,
            request_id=state.request.request_id,
            payload=_report_payload(state.request),
        )

    assert state.request.state == REQUEST_INTERRUPTED
    assert state.request.invalidated_at == invalidated_at
    assert state.attempt.finished_at == invalidated_at
    assert state.attempt.evidence == original_evidence
    assert not state.reports


@pytest.mark.asyncio
async def test_duplicate_late_report_is_idempotent_and_conflict_is_rejected(
    monkeypatch,
):
    _allow_test_review(monkeypatch)
    state = _lifecycle_state(REQUEST_INTERRUPTED)
    state.request.invalidated_at = datetime.now(timezone.utc)
    state.attempt.finished_at = state.request.invalidated_at
    db = FakeSession(state)
    payload = _report_payload(state.request)

    first, created = await execution_requests.receive_report(
        db,
        device=state.device,
        request_id=state.request.request_id,
        payload=payload,
    )
    duplicate, duplicate_created = await execution_requests.receive_report(
        db,
        device=state.device,
        request_id=state.request.request_id,
        payload=payload,
    )

    assert created is True
    assert duplicate_created is False
    assert duplicate is first
    assert len(state.reports) == 1
    conflicting = {**payload, "state": "failed"}
    with pytest.raises(execution_requests.ExecutionRequestConflict):
        await execution_requests.receive_report(
            db,
            device=state.device,
            request_id=state.request.request_id,
            payload=conflicting,
        )
    assert state.request.state == REQUEST_INTERRUPTED
    assert len(state.reports) == 1


@pytest.mark.asyncio
async def test_ordinary_report_still_receives_report_received_state(monkeypatch):
    _allow_test_review(monkeypatch)
    state = _lifecycle_state(REQUEST_EXECUTING)

    report, created = await execution_requests.receive_report(
        FakeSession(state),
        device=state.device,
        request_id=state.request.request_id,
        payload=_report_payload(state.request),
    )

    assert created is True
    assert report.state == "completed"
    assert state.request.state == REQUEST_REPORT_RECEIVED
    assert state.attempt.finished_at is not None
    assert state.attempt.outcome == "attempted"


@pytest.mark.asyncio
async def test_report_is_bound_to_authenticated_device(monkeypatch):
    _allow_test_review(monkeypatch)
    state = _lifecycle_state(REQUEST_INTERRUPTED)
    wrong_device = SimpleNamespace(id=99, user_id=1, status="active")

    with pytest.raises(execution_requests.ExecutionRequestNotFound):
        await execution_requests.receive_report(
            FakeSession(state),
            device=wrong_device,
            request_id=state.request.request_id,
            payload=_report_payload(state.request),
        )

    assert not state.reports
    assert state.request.state == REQUEST_INTERRUPTED


@pytest.mark.asyncio
async def test_report_payload_cannot_change_bound_attempt(monkeypatch):
    _allow_test_review(monkeypatch)
    state = _lifecycle_state(REQUEST_INTERRUPTED)
    payload = _report_payload(state.request)
    payload["execution_attempt_id"] = 99

    with pytest.raises(execution_requests.ExecutionRequestForbidden):
        await execution_requests.receive_report(
            FakeSession(state),
            device=state.device,
            request_id=state.request.request_id,
            payload=payload,
        )

    assert not state.reports
    assert state.request.state == REQUEST_INTERRUPTED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "binding",
    ["device_user", "project_owner", "delivery_task", "run_task", "attempt"],
)
async def test_authorization_rejects_mismatched_lifecycle_binding(
    monkeypatch, binding
):
    _allow_test_review(monkeypatch)
    state = _lifecycle_state(REQUEST_INTERRUPTED)
    if binding == "device_user":
        state.device.user_id = 2
    elif binding == "project_owner":
        state.project.user_id = 2
    elif binding == "delivery_task":
        state.delivery.experience_id = 2
    elif binding == "run_task":
        state.run.experience_id = 2
    else:
        state.attempt.evidence["execution_request_id"] = "other-request"

    with pytest.raises(execution_requests.ExecutionRequestForbidden):
        await execution_requests._validate_authorization(
            FakeSession(state),
            request=state.request,
            authenticated_device=state.device,
            lock=True,
        )


@pytest.mark.asyncio
async def test_concurrent_revoke_and_report_preserve_terminal_request_state(
    monkeypatch,
):
    _allow_test_review(monkeypatch)
    state = _lifecycle_state(REQUEST_EXECUTING)

    async def revoke():
        return await execution_requests.invalidate_request(
            FakeSession(state),
            user_id=state.request.user_id,
            task_id=state.delivery.experience_id,
            request_id=state.request.request_id,
            reason="Owner revoked execution.",
        )

    async def report():
        return await execution_requests.receive_report(
            FakeSession(state),
            device=state.device,
            request_id=state.request.request_id,
            payload=_report_payload(state.request),
        )

    outcomes = await asyncio.gather(revoke(), report(), return_exceptions=True)

    assert state.request.state in {
        REQUEST_INTERRUPTED,
        REQUEST_REPORT_RECEIVED,
    }
    assert state.attempt.finished_at is not None
    assert state.attempt.outcome == "attempted"
    if state.request.state == REQUEST_INTERRUPTED:
        assert any(isinstance(item, tuple) and item[1] for item in outcomes)
        assert state.attempt.evidence["request_state"] == REQUEST_INTERRUPTED
    else:
        assert any(
            isinstance(item, execution_requests.ExecutionRequestConflict)
            for item in outcomes
        )


@pytest.mark.asyncio
async def test_bulk_invalidation_reconciles_reserved_attempt():
    state = _lifecycle_state(REQUEST_ISSUED)
    state.request.is_executed = False
    state.attempt.started_at = None
    db = FakeSession(state)

    count = await execution_requests.invalidate_requests(
        db,
        device_id=state.request.device_id,
        reason="Device authorization was revoked.",
    )

    assert count == 1
    assert state.request.state == execution_requests.REQUEST_INVALIDATED
    assert state.attempt.finished_at is not None
    assert state.attempt.evidence["execution_outcome"] == "not_started"
