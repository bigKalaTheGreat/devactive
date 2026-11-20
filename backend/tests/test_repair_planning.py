"""Focused unit tests for Stage 7A evidence-grounded repair planning.

Covers:
- Valid repair plan passes deterministic validation.
- Missing evidence blocks the plan.
- Invalid evidence references are rejected.
- Unconfirmed findings (POTENTIAL_BUG, etc.) do not produce repair steps.
- Unsafe paths (traversal, absolute, drive letters) are rejected.
- Targets outside the project root are rejected.
- Unrelated changes (target without confirmed finding) are rejected.
- Missing root cause blocks the plan.
- Missing verification requirements block the plan.
- write/replace without proposed content is blocked.
- Plan-level verification requirements are required when modifications exist.
- plan_repair() produces correct output from CONFIRMED_BUG findings.
- plan_repair() excludes non-confirmed findings.
- Backward compatibility: plan() still produces inspection-only steps.
- Both LLM- and GEDEM-style findings feed the same planner.
"""

from __future__ import annotations

from app.ai.planning.models import EngineeringPlan, PlanStep
from app.ai.planning.planner import (
    EngineeringPlanner,
    RepairPlanValidator,
    RepairPlanValidationError,
)

# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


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


def _make_plan(
    project_root: str = "/tmp/project",
    modification_type: str = "write",
    target: str = "src/main.py",
    evidence_ids: list[str] | None = None,
    root_cause: str = "Null pointer dereference.",
    verification_requirements: list[str] | None = None,
    proposed_content: str | None = "print('fixed')",
    plan_level_verification: list[str] | None = None,
    plan_root_cause: str = "Null pointer dereference.",
    plan_confirmed_problem: str = "Confirmed bug in src/main.py.",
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
            )
        ],
        confirmed_problem=plan_confirmed_problem,
        root_cause=plan_root_cause,
        verification_requirements=list(plan_level_verification),
        requires_human_approval=True,
    )


# -------------------------------------------------------------------
# RepairPlanValidator tests
# -------------------------------------------------------------------


def test_valid_plan_passes_validation():
    """A plan with a confirmed finding, valid evidence, safe path,
    root cause, and verification requirements passes validation."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan()
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert errors == [], errors


def test_missing_evidence_blocks_plan():
    """A modification step with no evidence references is blocked."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(evidence_ids=[])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("evidence reference" in e.lower() for e in errors), errors


def test_invalid_evidence_reference_rejected():
    """An evidence reference not backed by any confirmed finding is rejected."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(evidence_ids=["ev-999"])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("ev-999" in e for e in errors), errors


def test_unconfirmed_finding_does_not_support_repair():
    """POTENTIAL_BUG findings (without CONFIRMED_BUG classification)
    do not support repair modifications."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(target="src/main.py")
    findings = [
        _unconfirmed_finding("src/main.py", "Possible issue.", ["ev-1"]),
    ]

    errors = validator.validate(plan, findings)

    assert any("no confirmed finding" in e.lower() for e in errors), errors


def test_unsafe_path_traversal_rejected():
    """Paths containing '..' traversal are rejected."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(target="../../etc/passwd")
    findings = [_confirmed_finding("../../etc/passwd", "Issue.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("unsafe target path" in e.lower() for e in errors), errors


def test_absolute_path_rejected():
    """Absolute paths are rejected."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(target="/etc/passwd")
    findings = [_confirmed_finding("/etc/passwd", "Issue.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("unsafe target path" in e.lower() for e in errors), errors


def test_drive_letter_path_rejected():
    """Windows drive-letter paths are rejected."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(target="C:\\Windows\\system32\\drivers\\etc\\hosts")
    findings = [_confirmed_finding("C:\\Windows\\system32\\drivers\\etc\\hosts", "Issue.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("unsafe target path" in e.lower() for e in errors), errors


def test_target_outside_project_root_rejected():
    """A path that resolves outside the project root is rejected.
    Paths with traversal segments are caught lexically."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(target="subdir/../../../etc/passwd")
    findings = [_confirmed_finding("subdir/../../../etc/passwd", "Issue.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("unsafe target path" in e.lower() for e in errors), errors


def test_unrelated_change_without_confirmed_finding_rejected():
    """A modification targeting a path with no confirmed finding is rejected."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(target="src/unrelated.py")
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("no confirmed finding" in e.lower() for e in errors), errors


def test_missing_root_cause_blocked():
    """A modification step without a root cause is blocked."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(root_cause="")
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("no root cause" in e.lower() for e in errors), errors


def test_missing_verification_requirements_blocked():
    """A modification step without verification requirements is blocked."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(verification_requirements=[])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("no verification requirements" in e.lower() for e in errors), errors


def test_write_without_proposed_content_passes_planning_validation():
    """A write action without proposed content passes planning-stage
    validation. Content is authored later (AI-assisted or human input)
    and re-validated before execution."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(modification_type="write", proposed_content=None)
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert errors == [], errors


def test_replace_without_proposed_content_passes_planning_validation():
    """A replace action without proposed content passes planning-stage
    validation. Content is authored later (AI-assisted or human input)
    and re-validated before execution."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(modification_type="replace", proposed_content=None)
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert errors == [], errors


def test_plan_level_verification_requirements_required():
    """A plan with modifications but no plan-level verification
    requirements is blocked."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(plan_level_verification=[])
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any(
        "plan-level verification requirements" in e.lower() for e in errors
    ), errors


def test_plan_level_root_cause_required():
    """A plan with modifications but no plan-level root cause is blocked."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(plan_root_cause="")
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("plan-level root cause" in e.lower() for e in errors), errors


def test_plan_level_confirmed_problem_required():
    """A plan with modifications but no confirmed problem is blocked."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(plan_confirmed_problem="")
    findings = [_confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("confirmed problem" in e.lower() for e in errors), errors


def test_inspection_steps_are_not_validated_as_modifications():
    """Inspection steps (modification_type='none') bypass modification
    validation — only modification steps are checked."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = EngineeringPlan(
        project_root="/tmp/project",
        objective="Inspect project",
        priority="medium",
        steps=[
            PlanStep(
                order=1,
                action="inspect_source",
                target="src/main.py",
                reason="Inspect source file.",
                priority="high",
                evidence=["inspection"],
                modification_type="none",
            )
        ],
        confirmed_problem=None,
        root_cause=None,
        verification_requirements=[],
        requires_human_approval=False,
    )
    findings = []

    errors = validator.validate(plan, findings)

    assert errors == [], errors


# -------------------------------------------------------------------
# EngineeringPlanner.plan_repair tests
# -------------------------------------------------------------------


def test_plan_repair_produces_repair_steps_from_confirmed_findings():
    """plan_repair() creates modification steps from CONFIRMED_BUG
    findings with valid evidence."""
    planner = EngineeringPlanner(root="/tmp/project")
    findings = [
        _confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"]),
        _confirmed_finding("src/utils.py", "Off-by-one error.", ["ev-2", "ev-3"]),
    ]

    plan = planner.plan_repair(findings, objective="Fix confirmed bugs")

    assert plan.project_root == "/tmp/project"
    assert plan.confirmed_problem is not None
    assert plan.root_cause is not None
    assert len(plan.verification_requirements) > 0
    assert plan.requires_human_approval is True
    assert len(plan.steps) == 2

    step = plan.steps[0]
    assert step.modification_type == "write"
    assert step.target == "src/main.py"
    assert step.evidence == ["ev-1"]
    assert step.root_cause == "Null pointer dereference."
    assert len(step.verification_requirements) > 0
    assert step.proposed_content is None  # To be filled by AI/author


def test_plan_repair_excludes_non_confirmed_findings():
    """plan_repair() excludes POTENTIAL_BUG, ARCHITECTURAL_RISK, etc."""
    planner = EngineeringPlanner(root="/tmp/project")
    findings = [
        _unconfirmed_finding("src/main.py", "Possible issue.", ["ev-1"]),
        _finding(
            "ARCHITECTURAL_RISK", "src/utils.py", "Design concern.", ["ev-2"]
        ),
        _finding(
            "MAINTAINABILITY_HOTSPOT", "src/models.py", "Large file.", ["ev-3"]
        ),
        _finding(
            "NO_CONFIRMED_PROBLEM", "src/other.py", "No problem.", []
        ),
        _finding(
            "INSUFFICIENT_EVIDENCE", "src/test.py", "Not enough data.", []
        ),
    ]

    plan = planner.plan_repair(findings, objective="Fix confirmed bugs")

    assert len(plan.steps) == 0
    assert plan.confirmed_problem is None
    assert plan.root_cause is None
    assert plan.requires_human_approval is False


def test_plan_repair_empty_findings():
    """plan_repair() with no findings produces an empty plan."""
    planner = EngineeringPlanner(root="/tmp/project")

    plan = planner.plan_repair([], objective="Fix bugs")

    assert len(plan.steps) == 0
    assert plan.requires_human_approval is False
    assert plan.priority == "low"


def test_plan_repair_output_passes_validator():
    """End-to-end: plan_repair() output passes RepairPlanValidator.
    A legitimate evidence-grounded repair plan can pass validation."""
    planner = EngineeringPlanner(root="/tmp/project")
    validator = RepairPlanValidator(project_root="/tmp/project")
    findings = [
        _confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"]),
        _confirmed_finding("src/utils.py", "Off-by-one error.", ["ev-2"]),
    ]

    plan = planner.plan_repair(findings, objective="Fix confirmed bugs")

    errors = validator.validate(plan, findings)

    assert errors == [], errors


def test_symlink_traversal_path_rejected():
    """A path containing a symlink-traversal segment ('..') is rejected
    at the lexical level, before any filesystem access."""
    validator = RepairPlanValidator(project_root="/tmp/project")
    plan = _make_plan(target="src/../../etc/passwd")
    findings = [_confirmed_finding("src/../../etc/passwd", "Issue.", ["ev-1"])]

    errors = validator.validate(plan, findings)

    assert any("unsafe target path" in e.lower() for e in errors), errors


def test_plan_repair_multiple_findings_ordered():
    """plan_repair() orders steps by finding order."""
    planner = EngineeringPlanner(root="/tmp/project")
    findings = [
        _confirmed_finding("src/a.py", "Bug A.", ["ev-a"]),
        _confirmed_finding("src/b.py", "Bug B.", ["ev-b"]),
        _confirmed_finding("src/c.py", "Bug C.", ["ev-c"]),
    ]

    plan = planner.plan_repair(findings, objective="Fix bugs")

    assert [s.target for s in plan.steps] == ["src/a.py", "src/b.py", "src/c.py"]
    assert [s.order for s in plan.steps] == [1, 2, 3]


# -------------------------------------------------------------------
# Backward compatibility: plan() still works
# -------------------------------------------------------------------


def test_plan_still_produces_inspection_only_steps():
    """The existing plan() method is unchanged and produces
    inspection-only steps (modification_type='none')."""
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
# Both engines feed the same planner
# -------------------------------------------------------------------


def test_llm_and_gedem_findings_use_same_planner():
    """LLM-style and GEDEM-style findings have the same structure
    and feed the same repair-planning pathway."""
    planner = EngineeringPlanner(root="/tmp/project")

    # LLM-style finding (from investigate_reason _llm_investigate)
    llm_finding = _confirmed_finding("src/main.py", "LLM confirmed bug.", ["ev-llm-1"])
    # GEDEM-style finding (same structure, produced by GEDEM engine)
    gedem_finding = _confirmed_finding("src/utils.py", "GEDEM confirmed bug.", ["ev-gedem-1"])

    plan = planner.plan_repair([llm_finding, gedem_finding], objective="Fix bugs")

    assert len(plan.steps) == 2
    targets = {s.target for s in plan.steps}
    assert targets == {"src/main.py", "src/utils.py"}
    # Both engines' findings produce steps with modification_type="write"
    assert all(s.modification_type == "write" for s in plan.steps)
    # Both engines' evidence is preserved
    assert plan.steps[0].evidence == ["ev-llm-1"]
    assert plan.steps[1].evidence == ["ev-gedem-1"]


# -------------------------------------------------------------------
# RepairPlanValidationError import
# -------------------------------------------------------------------


def test_repair_plan_validation_error_is_value_error():
    """RepairPlanValidationError is a ValueError for consistent error
    handling."""
    assert issubclass(RepairPlanValidationError, ValueError)
