"""Focused exact-attempt association tests for Milestone 3 Stage 3."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.ai.lifecycle import controller as lifecycle_module
from app.ai.lifecycle.controller import LifecycleController, LifecycleError
from app.ai.lifecycle.correction import CorrectionController
from app.ai.lifecycle.execution_requests import (
    ExecutionRequestForbidden,
    get_request_for_delivery,
)


class FakeResult:
    def __init__(self, value=None):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class FakeSession:
    def __init__(self, values=()):
        self.values = list(values)
        self.commits = 0

    async def execute(self, _statement):
        value = self.values.pop(0) if self.values else None
        return FakeResult(value)

    async def commit(self):
        self.commits += 1

    async def refresh(self, _record):
        return None


def _context():
    request = SimpleNamespace(
        request_id="request-1",
        execution_attempt_id=31,
        correction_run_id=41,
    )
    experience = SimpleNamespace(id=11, verification_task_id=21)
    attempt = SimpleNamespace(
        id=31,
        experience_id=11,
        evidence={"execution_request_id": "request-1"},
        verification_run_id=None,
        evaluation_id=None,
        finished_at=None,
        outcome="attempted",
    )
    task = SimpleNamespace(id=21)
    run = SimpleNamespace(id=51, task_id=21)
    evaluation = SimpleNamespace(
        id=61, task_id=21, run_id=51, decision="VERIFIED"
    )
    return request, experience, attempt, task, run, evaluation


@pytest.mark.asyncio
async def test_verification_engine_links_exact_reserved_attempt(monkeypatch):
    request, experience, attempt, task, run, evaluation = _context()
    session = FakeSession([run, None])
    controller = LifecycleController()

    async def get_task(_db, task_id):
        assert task_id == task.id
        return task

    async def evaluate_run(_db, *, task, run_id):
        assert task.id == task_id
        assert run_id == run.id
        return {"evaluation": evaluation, "criterion_evaluations": []}

    task_id = task.id
    monkeypatch.setattr(lifecycle_module, "verification_service", SimpleNamespace(
        get_task=get_task,
        evaluate_run=evaluate_run,
    ))

    report = await controller.evaluate_device_attempt(
        session,
        experience=experience,
        attempt=attempt,
        request=request,
        run_id=run.id,
    )

    assert attempt.verification_run_id == run.id
    assert attempt.evaluation_id == evaluation.id
    assert attempt.evidence["verification_request_id"] == request.request_id
    assert report["evaluation"] is evaluation
    assert session.commits == 2


@pytest.mark.asyncio
async def test_mismatched_attempt_is_rejected_before_association():
    request, experience, attempt, _, _, _ = _context()
    request.execution_attempt_id = 999
    controller = LifecycleController()

    with pytest.raises(LifecycleError, match="do not match"):
        await controller.associate_device_verification_run(
            FakeSession(),
            experience=experience,
            attempt=attempt,
            request=request,
            run_id=51,
        )


@pytest.mark.asyncio
async def test_verification_run_for_another_task_is_rejected(monkeypatch):
    request, experience, attempt, task, _, _ = _context()
    controller = LifecycleController()

    async def get_task(_db, _task_id):
        return task

    monkeypatch.setattr(
        lifecycle_module,
        "verification_service",
        SimpleNamespace(get_task=get_task),
    )
    with pytest.raises(LifecycleError, match="does not belong"):
        await controller.associate_device_verification_run(
            FakeSession([None]),
            experience=experience,
            attempt=attempt,
            request=request,
            run_id=51,
        )


@pytest.mark.asyncio
async def test_mismatched_verification_run_is_rejected(monkeypatch):
    request, experience, attempt, task, run, evaluation = _context()
    evaluation.run_id = 999
    session = FakeSession([run, None])
    controller = LifecycleController()

    async def get_task(_db, _task_id):
        return task

    async def evaluate_run(_db, *, task, run_id):
        return {"evaluation": evaluation, "criterion_evaluations": []}

    monkeypatch.setattr(lifecycle_module, "verification_service", SimpleNamespace(
        get_task=get_task,
        evaluate_run=evaluate_run,
    ))

    with pytest.raises(LifecycleError, match="another run"):
        await controller.evaluate_device_attempt(
            session,
            experience=experience,
            attempt=attempt,
            request=request,
            run_id=run.id,
        )
    assert attempt.evaluation_id is None


@pytest.mark.asyncio
async def test_correction_finalizes_from_attempt_linked_evaluation():
    request, experience, attempt, _, _, evaluation = _context()
    attempt.verification_run_id = evaluation.run_id
    attempt.evaluation_id = evaluation.id
    attempt.evidence["verification_request_id"] = request.request_id
    correction_run = SimpleNamespace(
        id=request.correction_run_id,
        experience_id=experience.id,
        correction_attempt_id=None,
        evaluation_id=None,
        stop_reason="approval_required",
        detail=None,
        finished_at=None,
    )
    session = FakeSession([evaluation])

    result = await CorrectionController().finalize_device_attempt(
        session,
        experience=experience,
        correction_run=correction_run,
        attempt=attempt,
        request=request,
    )

    assert result.stop_reason == "verified"
    assert result.correction_attempt_id == attempt.id
    assert result.evaluation_id == evaluation.id
    assert attempt.outcome == "success"


@pytest.mark.asyncio
async def test_other_attempt_evaluation_cannot_finalize_request():
    request, experience, attempt, _, _, _ = _context()
    attempt.verification_run_id = 51
    attempt.evaluation_id = 61
    attempt.evidence["verification_request_id"] = request.request_id
    correction_run = SimpleNamespace(
        id=request.correction_run_id,
        experience_id=experience.id,
        correction_attempt_id=None,
        evaluation_id=None,
        stop_reason="approval_required",
        detail=None,
        finished_at=None,
    )

    with pytest.raises(LifecycleError, match="unavailable"):
        await CorrectionController().finalize_device_attempt(
            FakeSession([None]),
            experience=experience,
            correction_run=correction_run,
            attempt=attempt,
            request=request,
        )


@pytest.mark.asyncio
async def test_request_for_another_device_is_not_silently_treated_as_absent():
    request = SimpleNamespace(device_id=71, user_id=61)
    device = SimpleNamespace(id=72, user_id=61)

    with pytest.raises(ExecutionRequestForbidden, match="another device"):
        await get_request_for_delivery(
            FakeSession([request]),
            device=device,
            delivery_id=5,
            include_status=True,
        )
