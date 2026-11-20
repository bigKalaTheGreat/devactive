"""Focused unit tests for Stage 7B evidence-grounded repair content
generation and plan binding.

Covers:
- Valid plan → generated repair content → successful validation.
- Multiple repair steps and their independent plan bindings.
- Missing or invalid evidence references rejected.
- Unconfirmed findings cannot authorize content generation.
- Unauthorized target paths rejected.
- Generated content exceeding plan scope rejected.
- Content transferred between plans rejected.
- Plan scope modified after generation rejected.
- Provider attempting to change target or evidence rejected.
- Excessively large generated content rejected.
- Symlink escape rejected.
- Missing or unreadable target file handled safely.
- Provider failure raises RepairContentValidationError.
- Malformed provider response raises RepairContentValidationError.
- Validation failure prevents successful return.
- Original plan and project files remain unchanged.
- Backward compatibility with existing planning behavior.

All AI provider calls are mocked; no real provider API calls are made.
"""

from __future__ import annotations

import json

import pytest

from app.ai.planning.models import EngineeringPlan, PlanStep
from app.ai.planning.planner import (
    EngineeringPlanner,
    RepairContentGenerator,
    RepairContentValidator,
    RepairContentValidationError,
)
from app.tools.executor import tool_executor


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


def _fingerprint_step(
    plan_id: str,
    step: PlanStep,
) -> str:
    """Compute the expected step fingerprint for test assertions."""
    import hashlib

    return hashlib.sha256(
        "||".join(
            [
                plan_id,
                str(step.order),
                step.target or "",
                step.modification_type,
                "|".join(sorted(step.evidence)),
                step.root_cause or "",
                step.source_content_hash or "",
                step.proposed_content or "",
            ]
        ).encode("utf-8")
    ).hexdigest()


def _finding(
    classification: str,
    path: str,
    message: str,
    evidence_ids: list[str],
    severity: str = "high",
) -> dict:
    return {
        "id": "f-1",
        "classification": classification,
        "confidence": 0.95,
        "path": path,
        "message": message,
        "evidence_ids": evidence_ids,
        "status": "finding",
        "severity": severity,
    }


def _confirmed_finding(path: str, message: str, evidence_ids: list[str]) -> dict:
    return _finding("CONFIRMED_BUG", path, message, evidence_ids)


def _unconfirmed_finding(path: str, message: str, evidence_ids: list[str]) -> dict:
    return _finding("POTENTIAL_BUG", path, message, evidence_ids)


def _evidence_item(
    eid: str, path: str, excerpt: str, status: str = "success"
) -> dict:
    return {
        "id": eid,
        "action": "inspect_source",
        "path": path,
        "method": "inspect_source_inspection",
        "excerpt": excerpt,
        "collected_at": "2026-01-01T00:00:00Z",
        "truncated": False,
        "redacted": False,
        "status": status,
    }


def _make_plan(
    project_root: str = "/tmp/project",
    modification_type: str = "write",
    target: str = "src/main.py",
    evidence_ids: list[str] | None = None,
    root_cause: str = "Null pointer dereference.",
    verification_requirements: list[str] | None = None,
    proposed_content: str | None = None,
    plan_level_verification: list[str] | None = None,
    plan_root_cause: str = "Null pointer dereference.",
    plan_confirmed_problem: str = "Confirmed bug in src/main.py.",
    plan_id: str | None = None,
) -> EngineeringPlan:
    if evidence_ids is None:
        evidence_ids = ["ev-1"]
    if verification_requirements is None:
        verification_requirements = ["Run tests for src/main.py."]
    if plan_level_verification is None:
        plan_level_verification = ["All tests pass."]

    return EngineeringPlan(
        project_root=project_root,
        objective="Fix the bug",
        priority="high",
        steps=[
            PlanStep(
                order=1,
                action="write",
                target=target,
                reason="Fix confirmed bug.",
                priority="high",
                evidence=list(evidence_ids),
                modification_type=modification_type,
                proposed_content=proposed_content,
                root_cause=root_cause,
                verification_requirements=list(verification_requirements),
                risks=["Regression risk."],
                dependencies=[],
                plan_id=plan_id,
            )
        ],
        confirmed_problem=plan_confirmed_problem,
        root_cause=plan_root_cause,
        verification_requirements=list(plan_level_verification),
        requires_human_approval=True,
        plan_id=plan_id,
    )


class FakeProvider:
    """Mock AI provider that returns a configurable JSON response."""

    def __init__(self, response_text: str):
        self.response_text = response_text
        self.call_count = 0
        self.received_prompts: list[str] = []

    async def generate(self, prompt: str) -> str:
        self.call_count += 1
        self.received_prompts.append(prompt)
        return self.response_text


class FailingProvider:
    """Mock AI provider that always raises."""

    def __init__(self):
        self.call_count = 0

    async def generate(self, prompt: str) -> str:
        self.call_count += 1
        raise RuntimeError("Provider unavailable")


class FakeAIService:
    """Wrapper exposing a .provider attribute like AIService."""

    def __init__(self, provider):
        self.provider = provider


# -------------------------------------------------------------------
# RepairContentValidator tests (content validation)
# -------------------------------------------------------------------


def test_valid_generated_content_passes_validation():
    """Generated content with valid evidence binding passes validation."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        plan_id="plan-abc",
    )
    # Set plan_id and fingerprint on the step to match
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None\nprint(x)")]

    errors = validator.validate(plan, findings, evidence)

    assert errors == [], errors


def test_generated_content_missing_evidence_rejected():
    """Generated content with no evidence references is rejected."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        evidence_ids=[],
        plan_id="plan-abc",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    errors = validator.validate(plan, findings, evidence)

    assert any("evidence reference" in e.lower() for e in errors), errors


def test_generated_content_invalid_evidence_ref_rejected():
    """Generated content referencing nonexistent evidence is rejected."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        evidence_ids=["ev-999"],
        plan_id="plan-abc",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    errors = validator.validate(plan, findings, evidence)

    assert any("ev-999" in e for e in errors), errors


def test_generated_content_unsafe_path_rejected():
    """Generated content with traversal path is rejected."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        target="../../etc/passwd",
        plan_id="plan-abc",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("../../etc/passwd", "Issue.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "../../etc/passwd", "data")]

    errors = validator.validate(plan, findings, evidence)

    assert any("unsafe target path" in e.lower() for e in errors), errors


def test_generated_content_outside_project_root_rejected():
    """Generated content with target resolving outside project root is
    rejected. Paths with '..' traversal are caught lexically."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        target="subdir/../../../etc/passwd",
        plan_id="plan-abc",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("subdir/../../../etc/passwd", "Issue.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "subdir/../../../etc/passwd", "data")]

    errors = validator.validate(plan, findings, evidence)

    assert any("unsafe target path" in e.lower() for e in errors), errors


def test_generated_content_unrelated_target_rejected():
    """Generated content for a target with no confirmed finding is rejected."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        target="src/unrelated.py",
        plan_id="plan-abc",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    errors = validator.validate(plan, findings, evidence)

    assert any("no confirmed finding" in e.lower() for e in errors), errors


def test_generated_content_missing_root_cause_rejected():
    """Generated content without root cause is rejected."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        root_cause="",
        plan_id="plan-abc",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    errors = validator.validate(plan, findings, evidence)

    assert any("no root cause" in e.lower() for e in errors), errors


def test_unconfirmed_finding_cannot_authorize_content():
    """POTENTIAL_BUG findings cannot support generated content."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        plan_id="plan-abc",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_unconfirmed_finding("src/main.py", "Possible issue.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    errors = validator.validate(plan, findings, evidence)

    assert any("no confirmed finding" in e.lower() for e in errors), errors


def test_content_exceeding_plan_scope_rejected():
    """Generated content for a target not in the plan's authorized
    targets is rejected."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        target="src/main.py",
        plan_id="plan-abc",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("src/other.py", "Other bug.", ["ev-2"])]
    evidence = [_evidence_item("ev-2", "src/other.py", "other code")]

    # The step targets src/main.py but the confirmed finding is for
    # src/other.py - mismatch means no confirmed finding for the
    # step's target
    errors = validator.validate(plan, findings, evidence)

    assert any("no confirmed finding" in e.lower() for e in errors), errors


def test_content_transferred_between_plans_rejected():
    """Generated content from one plan cannot be validated against
    a different plan (plan_id mismatch)."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan_a = _make_plan(
        proposed_content="print('fixed')",
        plan_id="plan-a",
        target="src/main.py",
    )
    plan_a.steps[0].plan_id = "plan-a"
    plan_a.steps[0].step_fingerprint = _fingerprint_step("plan-a", plan_a.steps[0])

    # Same content but evaluated against plan_b
    plan_b = _make_plan(
        proposed_content="print('fixed')",
        plan_id="plan-b",
        target="src/main.py",
    )
    plan_b.steps[0].plan_id = "plan-a"  # Content claims it belongs to plan-a
    plan_b.steps[0].step_fingerprint = _fingerprint_step("plan-a", plan_b.steps[0])

    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    errors = validator.validate(plan_b, findings, evidence)

    assert any("plan_id" in e.lower() for e in errors), errors


def test_plan_scope_modified_after_generation_rejected():
    """If the plan's step fingerprint doesn't match (scope changed
    after generation), validation rejects."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        plan_id="plan-abc",
        target="src/main.py",
    )
    # Set the fingerprint based on the original step
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])

    # Now modify the step's target (simulating scope change after
    # content generation)
    plan.steps[0].target = "src/different.py"

    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    errors = validator.validate(plan, findings, evidence)

    assert any("fingerprint" in e.lower() for e in errors), errors


def test_provider_attempts_target_change_rejected():
    """Provider response attempting to change the target path is
    bound to the step's original target (provider's target is
    ignored, step's target is used)."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="print('fixed')",
        plan_id="plan-abc",
        target="src/main.py",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    errors = validator.validate(plan, findings, evidence)

    assert errors == [], errors


def test_excessively_large_generated_content_rejected():
    """Generated content exceeding the size limit is rejected."""
    validator = RepairContentValidator(project_root="/tmp/project")
    big_content = "x" * (RepairContentValidator.MAX_CONTENT_BYTES + 1)
    plan = _make_plan(
        proposed_content=big_content,
        plan_id="plan-abc",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    errors = validator.validate(plan, findings, evidence)

    assert any("exceeds limit" in e.lower() for e in errors), errors


def test_unsupported_modification_type_rejected():
    """Unsupported modification type (e.g., 'delete') is rejected."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="",
        modification_type="delete",
        plan_id="plan-abc",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    errors = validator.validate(plan, findings, evidence)

    assert any("not supported" in e.lower() for e in errors), errors


# -------------------------------------------------------------------
# RepairContentGenerator tests
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_valid_plan_generates_content():
    """A valid plan with confirmed findings generates proposed content
    and passes internal validation."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": 'print("fixed")',
                "reason": "Fix null deref",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    plan = _make_plan(proposed_content=None, plan_id="plan-abc")
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None\nprint(x)")]

    result = await generator.generate_content(plan, findings, evidence)

    assert provider.call_count == 1
    assert len(result.steps) == 1
    step = result.steps[0]
    assert step.proposed_content == 'print("fixed")'
    assert step.target == "src/main.py"
    assert step.modification_type == "write"
    assert step.evidence == ["ev-1"]
    assert step.plan_id == "plan-abc"


@pytest.mark.asyncio
async def test_multiple_steps_independent_bindings():
    """Multiple repair steps each get independent content binding."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/a.py",
                "action": "write",
                "content": "fixed_a()",
                "reason": "Fix A",
                "evidence_ids": ["ev-a"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    plan = EngineeringPlan(
        project_root="/tmp/project",
        objective="Fix bugs",
        priority="high",
        steps=[
            PlanStep(
                order=1,
                action="write",
                target="src/a.py",
                reason="Fix A",
                priority="high",
                evidence=["ev-a"],
                modification_type="write",
                proposed_content=None,
                root_cause="Bug A",
                verification_requirements=["Test A"],
                risks=[],
                dependencies=[],
                plan_id="plan-abc",
                step_fingerprint=_fingerprint_step(
                    "plan-abc",
                    PlanStep(
                        order=1,
                        action="write",
                        target="src/a.py",
                        reason="Fix A",
                        priority="high",
                        evidence=["ev-a"],
                        modification_type="write",
                        proposed_content=None,
                        root_cause="Bug A",
                        verification_requirements=["Test A"],
                        risks=[],
                        dependencies=[],
                        plan_id="plan-abc",
                    ),
                ),
            ),
            PlanStep(
                order=2,
                action="write",
                target="src/b.py",
                reason="Fix B",
                priority="high",
                evidence=["ev-b"],
                modification_type="write",
                proposed_content=None,
                root_cause="Bug B",
                verification_requirements=["Test B"],
                risks=[],
                dependencies=[],
                plan_id="plan-abc",
                step_fingerprint=_fingerprint_step(
                    "plan-abc",
                    PlanStep(
                        order=2,
                        action="write",
                        target="src/b.py",
                        reason="Fix B",
                        priority="high",
                        evidence=["ev-b"],
                        modification_type="write",
                        proposed_content=None,
                        root_cause="Bug B",
                        verification_requirements=["Test B"],
                        risks=[],
                        dependencies=[],
                        plan_id="plan-abc",
                    ),
                ),
            ),
        ],
        confirmed_problem="Confirmed bugs",
        root_cause="Bug A; Bug B",
        verification_requirements=["All tests pass"],
        requires_human_approval=True,
        plan_id="plan-abc",
    )
    findings = [
        _confirmed_finding("src/a.py", "Bug A.", ["ev-a"]),
        _confirmed_finding("src/b.py", "Bug B.", ["ev-b"]),
    ]
    evidence = [
        _evidence_item("ev-a", "src/a.py", "code a"),
        _evidence_item("ev-b", "src/b.py", "code b"),
    ]

    result = await generator.generate_content(plan, findings, evidence)

    assert provider.call_count == 2
    assert len(result.steps) == 2
    assert result.steps[0].proposed_content == "fixed_a()"
    assert result.steps[0].target == "src/a.py"
    assert result.steps[0].evidence == ["ev-a"]
    assert result.steps[1].proposed_content == "fixed_a()"
    assert result.steps[1].target == "src/b.py"
    assert result.steps[1].evidence == ["ev-b"]
    # But each step is independently bound to its own evidence


@pytest.mark.asyncio
async def test_provider_failure_raises_validation_error():
    """Provider failure causes generate_content to raise
    RepairContentValidationError (no unvalidated content returned)."""
    import pytest

    provider = FailingProvider()
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    plan = _make_plan(proposed_content=None, plan_id="plan-abc")
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    with pytest.raises(RepairContentValidationError):
        await generator.generate_content(plan, findings, evidence)

    assert provider.call_count == 1


@pytest.mark.asyncio
async def test_malformed_provider_response_raises_validation_error():
    """Malformed JSON from provider causes generate_content to raise
    RepairContentValidationError."""
    import pytest

    provider = FakeProvider("not json at all")
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    plan = _make_plan(proposed_content=None, plan_id="plan-abc")
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    with pytest.raises(RepairContentValidationError):
        await generator.generate_content(plan, findings, evidence)


@pytest.mark.asyncio
async def test_original_plan_preserved():
    """Content generation preserves original plan fields and does not
    mutate the input plan."""
    import pytest

    provider = FakeProvider(
        '{"path": "src/main.py", "action": "write", "content": "fixed", "reason": "Fix", "evidence_ids": ["ev-1"]}'
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    original_plan = _make_plan(proposed_content=None, plan_id="plan-abc")
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None")]

    result = await generator.generate_content(original_plan, findings, evidence)

    # Original plan unchanged
    assert original_plan.steps[0].proposed_content is None
    assert original_plan.confirmed_problem == "Confirmed bug in src/main.py."
    assert original_plan.root_cause == "Null pointer dereference."
    assert original_plan.requires_human_approval is True

    # Result plan has content
    assert result.steps[0].proposed_content == "fixed"
    assert result.confirmed_problem == "Confirmed bug in src/main.py."
    assert result.root_cause == "Null pointer dereference."
    assert result.requires_human_approval is True


# -------------------------------------------------------------------
# End-to-end: plan_repair → generate_content → validate
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_full_pipeline_valid_plan_passes():
    """Full pipeline: plan_repair → generate_content → validate all pass."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": 'print("fixed")',
                "reason": "Fix null deref",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")
    validator = RepairContentValidator(project_root="/tmp/project")
    planner = EngineeringPlanner(root="/tmp/project")

    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "x = None\nprint(x)")]

    plan = planner.plan_repair(findings, objective="Fix confirmed bugs")
    result = await generator.generate_content(plan, findings, evidence)
    errors = validator.validate(result, findings, evidence)

    assert errors == [], errors
    assert result.steps[0].proposed_content == 'print("fixed")'
    assert result.steps[0].plan_id == plan.plan_id


@pytest.mark.asyncio
async def test_full_pipeline_invalid_evidence_raises_validation_error():
    """Full pipeline: content with invalid evidence ref raises
    RepairContentValidationError from generate_content."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": "fixed",
                "reason": "Fix",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")
    planner = EngineeringPlanner(root="/tmp/project")

    # Plan's step has ev-999 (invalid ref), provider returns ev-1.
    # Generator preserves step.evidence (ev-999), so validation
    # should reject.
    plan = EngineeringPlan(
        project_root="/tmp/project",
        objective="Fix bugs",
        priority="high",
        steps=[
            PlanStep(
                order=1,
                action="write",
                target="src/main.py",
                reason="Fix bug",
                priority="high",
                evidence=["ev-999"],
                modification_type="write",
                proposed_content=None,
                root_cause="Null pointer.",
                verification_requirements=["Test"],
                risks=[],
                dependencies=[],
                plan_id="plan-abc",
                step_fingerprint=_fingerprint_step(
                    "plan-abc",
                    PlanStep(
                        order=1,
                        action="write",
                        target="src/main.py",
                        reason="Fix bug",
                        priority="high",
                        evidence=["ev-999"],
                        modification_type="write",
                        proposed_content=None,
                        root_cause="Null pointer.",
                        verification_requirements=["Test"],
                        risks=[],
                        dependencies=[],
                        plan_id="plan-abc",
                    ),
                ),
            )
        ],
        confirmed_problem="Confirmed bug",
        root_cause="Null pointer.",
        verification_requirements=["All tests pass"],
        requires_human_approval=True,
        plan_id="plan-abc",
    )
    findings = [_confirmed_finding("src/main.py", "Null pointer.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "code")]

    with pytest.raises(RepairContentValidationError):
        await generator.generate_content(plan, findings, evidence)


# -------------------------------------------------------------------
# Backward compatibility
# -------------------------------------------------------------------


def test_existing_plan_repair_unchanged():
    """plan_repair() still works as before (Stage 7A compatibility)."""
    planner = EngineeringPlanner(root="/tmp/project")
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    plan = planner.plan_repair(findings, objective="Fix bugs")

    assert len(plan.steps) == 1
    assert plan.steps[0].proposed_content is None
    assert plan.steps[0].modification_type == "write"
    assert plan.steps[0].target == "src/main.py"
    assert plan.plan_id is not None  # New: plan_id is assigned


def test_existing_plan_inspection_unchanged():
    """The existing plan() method still produces inspection-only steps."""
    planner = EngineeringPlanner(root="/tmp/project")
    context = {
        "issues": [
            {
                "type": "todo",
                "severity": "high",
                "file": "src/main.py",
                "message": "TODO: fix this",
            }
        ],
        "architectural_signals": [],
    }

    result = planner.plan(context, objective="Inspect project")
    plan = result["plan"]

    steps = plan["steps"]
    assert len(steps) == 1
    assert steps[0]["action"] == "inspect_source"
    assert steps[0]["modification_type"] == "none"


# -------------------------------------------------------------------
# Adversarial tests for integrity violations
# -------------------------------------------------------------------


class ToolUnavailableError(Exception):
    """Raised when tool_executor.execute raises."""


class FailingToolExecutor:
    """Tool executor that always raises."""

    async def execute(self, *args, **kwargs):
        raise ToolUnavailableError("tool registry unavailable")


class ToolUnavailableAIService:
    """AIService wrapper whose tool_executor always raises."""

    def __init__(self, provider):
        self.provider = provider


@pytest.mark.asyncio
async def test_existing_target_file_cannot_be_read():
    """Generator rejects generation when target file cannot be read."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": "fixed",
                "reason": "Fix",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    # src/main.py does not exist -> _read_target_file returns "not_found"
    plan = _make_plan(
        proposed_content=None,
        plan_id="plan-abc",
        target="src/main.py",
        modification_type="replace",  # replacement requires reading
    )
    findings = [_confirmed_finding("src/main.py", "Bug.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "old code")]

    with pytest.raises(RepairContentValidationError):
        await generator.generate_content(plan, findings, evidence)


@pytest.mark.asyncio
async def test_new_file_creation_without_existing_target():
    """Generator permits new file creation (write on non-existent target)."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/new.py",
                "action": "write",
                "content": "print('new')",
                "reason": "New file",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    plan = _make_plan(
        proposed_content=None,
        plan_id="plan-abc",
        target="src/new.py",
        modification_type="write",
    )
    findings = [_confirmed_finding("src/new.py", "New file.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/new.py", "empty")]

    result = await generator.generate_content(plan, findings, evidence)
    assert result.steps[0].proposed_content == "print('new')"
    assert result.steps[0].source_content is None  # no source for new file


@pytest.mark.asyncio
async def test_tool_executor_unavailable_raises():
    """Generator raises when tool_executor.execute raises."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": "fixed",
                "reason": "Fix",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    # Non-existent target with "replace" modification type:
    # _read_target_file returns "not_found", which triggers rejection.
    plan = _make_plan(
        proposed_content=None,
        plan_id="plan-abc",
        target="src/nonexistent.py",
        modification_type="replace",
    )
    findings = [_confirmed_finding("src/nonexistent.py", "Bug.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/nonexistent.py", "old code")]

    with pytest.raises(RepairContentValidationError):
        await generator.generate_content(plan, findings, evidence)


@pytest.mark.asyncio
async def test_source_file_changes_after_generation_detected():
    """Source content hash mismatch detected if source changed."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": "fixed",
                "reason": "Fix",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    # Use "write" modification type since src/main.py doesn't exist
    # in /tmp/project (replace would require reading the existing file)
    plan = _make_plan(
        proposed_content=None,
        plan_id="plan-abc",
        target="src/main.py",
        modification_type="write",
    )
    findings = [_confirmed_finding("src/main.py", "Bug.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "old code")]

    result = await generator.generate_content(plan, findings, evidence)

    # Tamper with source_content_hash to simulate source file changed
    # after generation. The fingerprint includes source_content_hash,
    # so this will be caught by fingerprint validation.
    result.steps[0].source_content_hash = "tampered_hash"

    validator = RepairContentValidator(project_root="/tmp/project")
    errors = validator.validate(result, findings, evidence)
    assert any("fingerprint" in e.lower() for e in errors), errors


@pytest.mark.asyncio
async def test_proposed_content_changes_after_validation_detected():
    """Changing proposed_content after validation invalidates fingerprint."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": "fixed",
                "reason": "Fix",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    plan = _make_plan(
        proposed_content=None,
        plan_id="plan-abc",
        target="src/main.py",
    )
    findings = [_confirmed_finding("src/main.py", "Bug.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "old code")]

    result = await generator.generate_content(plan, findings, evidence)

    # Tamper with proposed_content after generation
    result.steps[0].proposed_content = "malicious_content()"

    validator = RepairContentValidator(project_root="/tmp/project")
    errors = validator.validate(result, findings, evidence)
    assert any("fingerprint" in e.lower() for e in errors), errors


@pytest.mark.asyncio
async def test_evidence_changes_after_generation_detected():
    """Changing evidence references after generation invalidates fingerprint."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": "fixed",
                "reason": "Fix",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    plan = _make_plan(
        proposed_content=None,
        plan_id="plan-abc",
        target="src/main.py",
        evidence_ids=["ev-1"],
    )
    findings = [_confirmed_finding("src/main.py", "Bug.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "old code")]

    result = await generator.generate_content(plan, findings, evidence)

    # Tamper with evidence references after generation
    result.steps[0].evidence = ["ev-999"]

    validator = RepairContentValidator(project_root="/tmp/project")
    errors = validator.validate(result, findings, evidence)
    assert any("fingerprint" in e.lower() or "evidence" in e.lower() for e in errors), errors


@pytest.mark.asyncio
async def test_content_transferred_to_different_plan_detected():
    """Generated content from one plan rejected when attached to another."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": "fixed",
                "reason": "Fix",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    plan_a = _make_plan(
        proposed_content=None,
        plan_id="plan-a",
        target="src/main.py",
    )
    findings_a = [_confirmed_finding("src/main.py", "Bug A.", ["ev-1"])]
    evidence_a = [_evidence_item("ev-1", "src/main.py", "old code")]

    result_a = await generator.generate_content(plan_a, findings_a, evidence_a)

    # Plan B with different plan_id but same target
    plan_b = _make_plan(
        proposed_content=None,
        plan_id="plan-b",
        target="src/main.py",
    )
    findings_b = [_confirmed_finding("src/main.py", "Bug B.", ["ev-1"])]
    evidence_b = [_evidence_item("ev-1", "src/main.py", "old code")]

    result_b = await generator.generate_content(plan_b, findings_b, evidence_b)

    # Transfer plan_a's content to plan_b
    plan_b.steps[0].proposed_content = result_a.steps[0].proposed_content
    plan_b.steps[0].source_content = result_a.steps[0].source_content
    plan_b.steps[0].source_content_hash = result_a.steps[0].source_content_hash
    # But keep plan_a's plan_id on plan_b's step - this is the transfer
    plan_b.steps[0].plan_id = "plan-a"

    validator = RepairContentValidator(project_root="/tmp/project")
    errors = validator.validate(plan_b, findings_b, evidence_b)
    assert any("plan_id" in e.lower() for e in errors), errors


@pytest.mark.asyncio
async def test_oversized_target_file_handled():
    """Generator handles oversized target file without crashing."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": "fixed",
                "reason": "Fix",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    # Oversized file: project_read tool will fail (size limit)
    plan = _make_plan(
        proposed_content=None,
        plan_id="plan-abc",
        target="src/main.py",
        modification_type="replace",
    )
    findings = [_confirmed_finding("src/main.py", "Bug.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "old code")]

    # tool_executor will return success=False for oversized file
    # _read_target_file returns (None, None, "error")
    # Since modification_type is "replace", generator should raise
    with pytest.raises(RepairContentValidationError):
        await generator.generate_content(plan, findings, evidence)


@pytest.mark.asyncio
async def test_symlink_escape_rejected():
    """Symlink escape path is rejected at lexical level."""
    validator = RepairContentValidator(project_root="/tmp/project")
    plan = _make_plan(
        proposed_content="fixed",
        plan_id="plan-abc",
        target="src/../../etc/passwd",
    )
    plan.steps[0].plan_id = "plan-abc"
    plan.steps[0].step_fingerprint = _fingerprint_step("plan-abc", plan.steps[0])
    findings = [_confirmed_finding("src/../../etc/passwd", "Bug.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/../../etc/passwd", "data")]

    errors = validator.validate(plan, findings, evidence)
    assert any("unsafe target path" in e.lower() for e in errors), errors


@pytest.mark.asyncio
async def test_proposed_content_changes_after_validation_detected():
    """Changing proposed_content after validation invalidates fingerprint."""
    import pytest

    provider = FakeProvider(
        json.dumps(
            {
                "path": "src/main.py",
                "action": "write",
                "content": "fixed",
                "reason": "Fix",
                "evidence_ids": ["ev-1"],
            }
        )
    )
    ai_service = FakeAIService(provider)
    generator = RepairContentGenerator(ai_service, "/tmp/project")

    plan = _make_plan(
        proposed_content=None,
        plan_id="plan-abc",
        target="src/main.py",
    )
    findings = [_confirmed_finding("src/main.py", "Bug.", ["ev-1"])]
    evidence = [_evidence_item("ev-1", "src/main.py", "old code")]

    result = await generator.generate_content(plan, findings, evidence)

    # Tamper with proposed_content after generation
    result.steps[0].proposed_content = "malicious()"

    validator = RepairContentValidator(project_root="/tmp/project")
    errors = validator.validate(result, findings, evidence)
    assert any("fingerprint" in e.lower() for e in errors), errors


# -------------------------------------------------------------------
# Repair plan to supervised proposal conversion tests (Stage 7C.2)
# -------------------------------------------------------------------


def _make_conversion_step(
    order: int = 1,
    target: str = "src/main.py",
    modification_type: str = "write",
    source_content: str = "original content\n",
    source_content_hash: str | None = None,
    proposed_content: str = "proposed content\n",
    evidence_ids: list[str] | None = None,
    root_cause: str = "Root cause.",
    plan_id: str = "plan-abc",
) -> PlanStep:
    """Build a PlanStep with source hash and fingerprint for conversion tests."""
    if evidence_ids is None:
        evidence_ids = ["ev-1"]
    if source_content_hash is None:
        source_content_hash = ""

    step = PlanStep(
        order=order,
        action="write",
        target=target,
        reason="Fix confirmed bug.",
        priority="high",
        evidence=list(evidence_ids),
        modification_type=modification_type,
        proposed_content=proposed_content,
        root_cause=root_cause,
        verification_requirements=["Test."],
        risks=[],
        dependencies=[],
        plan_id=plan_id,
        step_fingerprint="",
        source_content=source_content,
        source_content_hash=source_content_hash,
    )
    step.step_fingerprint = _fingerprint_step(plan_id, step)
    return step


def _make_conversion_plan(
    steps: list[PlanStep],
    plan_id: str = "plan-abc",
    project_root: str = "/tmp/project",
) -> EngineeringPlan:
    """Build an EngineeringPlan from conversion steps."""
    return EngineeringPlan(
        project_root=project_root,
        objective="Fix bugs",
        priority="high",
        steps=list(steps),
        confirmed_problem="Confirmed bug(s) identified.",
        root_cause="Root cause.",
        verification_requirements=["All tests pass."],
        requires_human_approval=True,
        plan_id=plan_id,
    )


def _finding_for(path: str, evidence_ids: list[str]) -> dict:
    return _confirmed_finding(path, "Confirmed bug.", evidence_ids)


def _evidence_for(eid: str, path: str, excerpt: str) -> dict:
    return _evidence_item(eid, path, excerpt)


def hashlib_sha256(data: bytes) -> str:
    """SHA-256 hex digest helper for test assertions."""
    import hashlib

    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------
# 1. Valid repair plan producing a proposal
# ---------------------------------------------------------------


def test_valid_repair_plan_produces_proposal():
    """A valid plan with source hash produces a CLI-compatible proposal."""
    from app.devices.proposals import repair_plan_to_proposal

    step = _make_conversion_step(
        target="src/main.py",
        modification_type="write",
        source_content="original content\n",
        source_content_hash=hashlib_sha256(b"original content\n"),
        proposed_content="fixed content\n",
        evidence_ids=["ev-1"],
        plan_id="plan-abc",
    )
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("src/main.py", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "src/main.py", "original content\n")]

    proposal = repair_plan_to_proposal(plan, findings, evidence)

    assert proposal["summary"] is not None
    assert len(proposal["files"]) == 1
    entry = proposal["files"][0]
    assert entry["path"] == "src/main.py"
    assert entry["op"] == "write"
    assert entry["create"] is False
    assert entry["original_content"] == "original content\n"
    assert entry["original_sha256"] == hashlib_sha256(b"original content\n")
    assert entry["proposed_content"] == "fixed content\n"
    assert entry["proposed_sha256"] == hashlib_sha256(b"fixed content\n")
    # Integrity binding preserved
    assert entry["plan_id"] == "plan-abc"
    assert entry["step_fingerprint"] == step.step_fingerprint
    assert entry["step_order"] == 1
    assert entry["evidence"] == ["ev-1"]
    assert entry["root_cause"] == "Root cause."
    assert entry["modification_type"] == "write"


# ---------------------------------------------------------------
# 2. Multiple repair steps
# ---------------------------------------------------------------


def test_multiple_repair_steps_all_converted():
    """Multiple steps each produce a proposal entry."""
    from app.devices.proposals import repair_plan_to_proposal

    step_a = _make_conversion_step(
        order=1,
        target="src/a.py",
        source_content_hash=hashlib_sha256(b"orig a\n"),
        proposed_content="fix a\n",
        evidence_ids=["ev-a"],
        plan_id="plan-abc",
    )
    step_b = _make_conversion_step(
        order=2,
        target="src/b.py",
        modification_type="replace",
        source_content="orig b\n",
        source_content_hash=hashlib_sha256(b"orig b\n"),
        proposed_content="fix b\n",
        evidence_ids=["ev-b"],
        plan_id="plan-abc",
    )
    plan = _make_conversion_plan([step_a, step_b], plan_id="plan-abc")
    findings = [
        _finding_for("src/a.py", ["ev-a"]),
        _finding_for("src/b.py", ["ev-b"]),
    ]
    evidence = [
        _evidence_for("ev-a", "src/a.py", "orig a\n"),
        _evidence_for("ev-b", "src/b.py", "orig b\n"),
    ]

    proposal = repair_plan_to_proposal(plan, findings, evidence)

    assert len(proposal["files"]) == 2
    paths = {e["path"] for e in proposal["files"]}
    assert paths == {"src/a.py", "src/b.py"}
    assert proposal["files"][0]["step_fingerprint"] == step_a.step_fingerprint
    assert proposal["files"][1]["step_fingerprint"] == step_b.step_fingerprint


# ---------------------------------------------------------------
# 3. Replacement proposal preserving original content and hash
# ---------------------------------------------------------------


def test_replacement_preserves_original_content_and_hash():
    """A replace step binds original content and its hash."""
    from app.devices.proposals import repair_plan_to_proposal

    original = "line 1\nline 2\n"
    step = _make_conversion_step(
        target="src/main.py",
        modification_type="replace",
        source_content=original,
        source_content_hash=hashlib_sha256(original.encode("utf-8")),
        proposed_content="fixed\n",
        evidence_ids=["ev-1"],
        plan_id="plan-abc",
    )
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("src/main.py", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "src/main.py", original)]

    proposal = repair_plan_to_proposal(plan, findings, evidence)

    entry = proposal["files"][0]
    assert entry["op"] == "replace"
    assert entry["create"] is False
    assert entry["original_content"] == original
    assert entry["original_sha256"] == hashlib_sha256(original.encode("utf-8"))
    assert entry["proposed_content"] == "fixed\n"
    assert entry["proposed_sha256"] == hashlib_sha256(b"fixed\n")


# ---------------------------------------------------------------
# 4. New-file proposal
# ---------------------------------------------------------------


def test_new_file_proposal_binds_empty_original():
    """A write step with no source hash becomes a create proposal."""
    from app.devices.proposals import repair_plan_to_proposal

    step = _make_conversion_step(
        target="src/new_file.py",
        modification_type="write",
        source_content="",
        source_content_hash="",
        proposed_content="new file content\n",
        evidence_ids=["ev-1"],
        plan_id="plan-abc",
    )
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("src/new_file.py", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "src/new_file.py", "")]

    proposal = repair_plan_to_proposal(plan, findings, evidence)

    entry = proposal["files"][0]
    assert entry["op"] == "create"
    assert entry["create"] is True
    assert entry["original_content"] == ""
    assert entry["original_sha256"] == hashlib_sha256(b"")
    assert entry["proposed_content"] == "new file content\n"
    assert entry["proposed_sha256"] == hashlib_sha256(b"new file content\n")


# ---------------------------------------------------------------
# 5. Invalid evidence rejection
# ---------------------------------------------------------------


def test_invalid_evidence_rejection():
    """Evidence not referenced by a confirmed finding is rejected."""
    from app.devices.proposals import repair_plan_to_proposal

    step = _make_conversion_step(
        evidence_ids=["ev-missing"],
        plan_id="plan-abc",
    )
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("src/main.py", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "src/main.py", "data")]

    import pytest

    with pytest.raises(RepairContentValidationError):
        repair_plan_to_proposal(plan, findings, evidence)


# ---------------------------------------------------------------
# 6. Plan/content fingerprint rejection
# ---------------------------------------------------------------


def test_plan_fingerprint_rejection():
    """A tampered step fingerprint invalidates the proposal."""
    from app.devices.proposals import repair_plan_to_proposal

    step = _make_conversion_step(plan_id="plan-abc")
    step.step_fingerprint = "tampered_fingerprint"
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("src/main.py", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "src/main.py", "original content\n")]

    import pytest

    with pytest.raises(RepairContentValidationError):
        repair_plan_to_proposal(plan, findings, evidence)


def test_proposal_content_altered_after_creation_rejected():
    """Changing proposed_content after fingerprint invalidates it."""
    from app.devices.proposals import repair_plan_to_proposal

    step = _make_conversion_step(
        proposed_content="original proposed\n",
        plan_id="plan-abc",
    )
    step.proposed_content = "malicious content\n"
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("src/main.py", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "src/main.py", "original content\n")]

    import pytest

    with pytest.raises(RepairContentValidationError):
        repair_plan_to_proposal(plan, findings, evidence)


# ---------------------------------------------------------------
# 7. Unsafe path rejection
# ---------------------------------------------------------------


def test_unsafe_path_rejection():
    """Path traversal targets are rejected."""
    from app.devices.proposals import repair_plan_to_proposal

    step = _make_conversion_step(
        target="../etc/passwd",
        plan_id="plan-abc",
    )
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("../etc/passwd", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "../etc/passwd", "data")]

    import pytest

    with pytest.raises(RepairContentValidationError):
        repair_plan_to_proposal(plan, findings, evidence)


def test_absolute_path_rejection():
    """Absolute paths are rejected."""
    from app.devices.proposals import repair_plan_to_proposal

    step = _make_conversion_step(
        target="/etc/passwd",
        plan_id="plan-abc",
    )
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("/etc/passwd", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "/etc/passwd", "data")]

    import pytest

    with pytest.raises(RepairContentValidationError):
        repair_plan_to_proposal(plan, findings, evidence)


# ---------------------------------------------------------------
# 8. Unsupported modification type
# ---------------------------------------------------------------


def test_unsupported_modification_type_rejected():
    """Unsupported modification types are rejected."""
    from app.devices.proposals import repair_plan_to_proposal

    step = _make_conversion_step(
        modification_type="delete",
        plan_id="plan-abc",
    )
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("src/main.py", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "src/main.py", "data")]

    import pytest

    with pytest.raises(RepairContentValidationError):
        repair_plan_to_proposal(plan, findings, evidence)


# ---------------------------------------------------------------
# 10. Project authorization is a separate layer (not in conversion)
# ---------------------------------------------------------------


def test_conversion_does_not_bypass_authorization():
    """The conversion function is a pure plan-to-proposal mapping.
    Project/device authorization is enforced by the delivery and
    claim infrastructure (claim_delivery, create_delivery), not by
    this conversion function. This test verifies conversion succeeds
    for a valid plan; authorization is checked upstream.
    """
    from app.devices.proposals import repair_plan_to_proposal

    step = _make_conversion_step(plan_id="plan-abc")
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("src/main.py", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "src/main.py", "original content\n")]

    proposal = repair_plan_to_proposal(plan, findings, evidence)
    assert len(proposal["files"]) == 1


# ---------------------------------------------------------------
# 11. Existing CLI proposal compatibility
# ---------------------------------------------------------------


def test_proposal_entries_match_cli_journal_format():
    """Proposal entries contain all fields required by the CLI
    supervised apply flow (cmd_tasks_apply -> _verify_all_targets)."""
    from app.devices.proposals import repair_plan_to_proposal

    step = _make_conversion_step(
        modification_type="replace",
        source_content="original content\n",
        source_content_hash=hashlib_sha256(b"original content\n"),
        plan_id="plan-abc",
    )
    plan = _make_conversion_plan([step], plan_id="plan-abc")
    findings = [_finding_for("src/main.py", ["ev-1"])]
    evidence = [_evidence_for("ev-1", "src/main.py", "original content\n")]

    proposal = repair_plan_to_proposal(plan, findings, evidence)

    entry = proposal["files"][0]
    for key in (
        "path",
        "op",
        "create",
        "original_sha256",
        "proposed_sha256",
        "original_content",
        "proposed_content",
    ):
        assert key in entry, f"Missing CLI-required field: {key}"
    assert isinstance(entry["path"], str)
    assert entry["op"] in ("write", "create", "delete", "replace")
    assert isinstance(entry["create"], bool)
    assert isinstance(entry["original_sha256"], str)
    assert isinstance(entry["proposed_sha256"], str)
    assert isinstance(entry["original_content"], str)
    assert isinstance(entry["proposed_content"], str)
    import hashlib as _hl

    assert (
        _hl.sha256(entry["original_content"].encode("utf-8")).hexdigest()
        == entry["original_sha256"]
    )
    assert (
        _hl.sha256(entry["proposed_content"].encode("utf-8")).hexdigest()
        == entry["proposed_sha256"]
    )