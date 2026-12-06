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

from datetime import datetime, timezone
import hashlib
import uuid

from app.ai.lifecycle.controller import lifecycle_controller
from app.ai.planning.models import EngineeringPlan, PlanStep
from app.ai.planning.planner import (
    EngineeringPlanner,
    RepairPlanValidator,
    RepairPlanValidationError,
)
from app.database.connection import AsyncSessionLocal
from app.database.models import (
    Device,
    EngineeringExperience,
    ManagedProject,
    User,
)
from app.security.password import hash_password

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


# -------------------------------------------------------------------
# Device-mode build_plan() integration tests
# -------------------------------------------------------------------


async def _create_test_user(db: AsyncSessionLocal, email: str | None = None) -> User:
    """Create a test user in the database."""
    email = email or f"rp_{uuid.uuid4().hex[:8]}@test.com"
    user = User(
        email=email,
        username=f"rp_{uuid.uuid4().hex[:6]}",
        password_hash=hash_password("TestPass123!"),
        email_verified=True,
        email_verified_at=datetime.now(timezone.utc),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def _create_device_and_project(
    db: AsyncSessionLocal, user: User
) -> tuple[Device, ManagedProject]:
    """Create a registered device and an authorized managed project."""
    device = Device(
        user_id=user.id,
        device_uuid=f"dev-{uuid.uuid4().hex[:12]}",
        platform="linux",
        hostname_label="test-device",
        credential_hash=hashlib.sha256(
            f"secret-{uuid.uuid4().hex}".encode()
        ).hexdigest(),
        credential_version=1,
        status="active",
    )
    db.add(device)
    await db.flush()

    project = ManagedProject(
        user_id=user.id,
        device_id=device.id,
        name="calc-project",
        local_path="/tmp/project",
        technologies=["python"],
        markers=[],
        status="authorized",
    )
    db.add(project)
    await db.commit()
    await db.refresh(device)
    await db.refresh(project)
    return device, project


async def _create_device_experience(
    db: AsyncSessionLocal, user: User, project: ManagedProject,
    findings: list[dict],
) -> EngineeringExperience:
    """Create an EngineeringExperience in device mode with investigation findings."""
    experience = EngineeringExperience(
        user_id=user.id,
        task_type="agent_console",
        title="Fix calculator bug",
        description="Fix the calculator add operation.",
        project_root="/tmp/project",
        status="attempted",
        evidence={
            "execution_mode": "device",
            "managed_project_id": project.id,
        },
        investigation={
            "findings": findings,
            "evidence": [],
            "status": "sufficient",
        },
    )
    db.add(experience)
    await db.commit()
    await db.refresh(experience)
    return experience


# -------------------------------------------------------------------
# Device-mode build_plan() integration tests
# -------------------------------------------------------------------


async def test_build_plan_device_mode_produces_repair_steps_from_confirmed_findings():
    """Device-mode build_plan() produces modification steps from
    CONFIRMED_BUG findings using EngineeringPlanner.plan_repair()."""
    async with AsyncSessionLocal() as db:
        user = await _create_test_user(db)
        device, project = await _create_device_and_project(db, user)
        findings = [
            _confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"]),
            _confirmed_finding("src/utils.py", "Off-by-one error.", ["ev-2"]),
        ]
        experience = await _create_device_experience(db, user, project, findings)

        plan = await lifecycle_controller.build_plan(
            db, experience=experience, objective="Fix confirmed bugs"
        )

        assert isinstance(plan, dict)
        assert plan["investigation_status"] == "sufficient"
        assert plan["evidence_count"] == 0
        assert plan["finding_count"] == 2

        steps = plan["steps"]
        assert len(steps) == 2

        targets = {s["target"] for s in steps}
        assert targets == {"src/main.py", "src/utils.py"}

        # All steps are modification steps (write/replace), not inspection-only
        assert all(s["modification_type"] in ("write", "replace") for s in steps)

        # Evidence and root cause are preserved
        step_by_target = {s["target"]: s for s in steps}
        assert step_by_target["src/main.py"]["evidence"] == ["ev-1"]
        assert step_by_target["src/main.py"]["root_cause"] == "Null pointer dereference."
        assert step_by_target["src/utils.py"]["evidence"] == ["ev-2"]
        assert step_by_target["src/utils.py"]["root_cause"] == "Off-by-one error."

        # Proposed content is None (CLI generates actual content)
        assert all(s["proposed_content"] is None for s in steps)

        # plan_id and step_fingerprint are set
        assert all(s["plan_id"] for s in steps)
        assert all(s["step_fingerprint"] for s in steps)


async def test_build_plan_device_mode_excludes_unconfirmed_findings():
    """Device-mode build_plan() excludes non-CONFIRMED_BUG findings."""
    async with AsyncSessionLocal() as db:
        user = await _create_test_user(db)
        device, project = await _create_device_and_project(db, user)
        findings = [
            _unconfirmed_finding("src/main.py", "Possible issue.", ["ev-1"]),
            _finding(
                "ARCHITECTURAL_RISK", "src/utils.py", "Design concern.", ["ev-2"]
            ),
        ]
        experience = await _create_device_experience(db, user, project, findings)

        plan = await lifecycle_controller.build_plan(
            db, experience=experience, objective="Fix bugs"
        )

        assert plan["investigation_status"] == "sufficient"
        assert plan["evidence_count"] == 0
        assert plan["finding_count"] == 2
        assert len(plan["steps"]) == 0


async def test_build_plan_device_mode_empty_findings():
    """Device-mode build_plan() with no findings produces an empty plan."""
    async with AsyncSessionLocal() as db:
        user = await _create_test_user(db)
        device, project = await _create_device_and_project(db, user)
        experience = await _create_device_experience(db, user, project, [])

        plan = await lifecycle_controller.build_plan(
            db, experience=experience, objective="Fix bugs"
        )

        assert plan["investigation_status"] == "sufficient"
        assert plan["evidence_count"] == 0
        assert plan["finding_count"] == 0
        assert len(plan["steps"]) == 0


async def test_build_plan_device_plan_compatible_with_repair_plan_to_proposal():
    """Device-mode build_plan() output is compatible with
    repair_plan_to_proposal()."""
    from app.ai.planning.planner import EngineeringPlanner
    from app.devices.proposals import repair_plan_to_proposal

    async with AsyncSessionLocal() as db:
        user = await _create_test_user(db)
        device, project = await _create_device_and_project(db, user)
        findings = [
            _confirmed_finding("src/main.py", "Null pointer dereference.", ["ev-1"]),
        ]
        experience = await _create_device_experience(db, user, project, findings)

        plan = await lifecycle_controller.build_plan(
            db, experience=experience, objective="Fix confirmed bugs"
        )

        # Reconstruct an EngineeringPlan from the plan dict
        plan_obj = EngineeringPlan(
            project_root=plan["project_root"],
            objective=plan["objective"],
            priority=plan["priority"],
            plan_id=plan["plan_id"],
            steps=[
                PlanStep(
                    order=s["order"],
                    action=s["action"],
                    target=s["target"],
                    reason=s["reason"],
                    priority=s["priority"],
                    evidence=s["evidence"],
                    modification_type=s["modification_type"],
                    proposed_content="print('fixed')",  # Simulate content generation
                    root_cause=s["root_cause"],
                    verification_requirements=s["verification_requirements"],
                    risks=s["risks"],
                    dependencies=s["dependencies"],
                    plan_id=s["plan_id"],
                    # step_fingerprint omitted: would be recomputed by
                    # RepairContentGenerator.generate_content()
                    source_content=s["source_content"],
                    source_content_hash=s["source_content_hash"]
                    or hashlib.sha256(b"").hexdigest(),  # Simulate source hash
                )
                for s in plan["steps"]
            ],
        )

        # repair_plan_to_proposal should accept this plan without validation errors
        proposal = repair_plan_to_proposal(
            plan_obj,
            investigation_findings=findings,
            evidence_items=[
                {
                    "id": "ev-1",
                    "action": "inspect_source",
                    "path": "src/main.py",
                    "excerpt": "def calculate(a, b, operation):\n    if operation == \"add\":\n        return a - b  # BUG\n    elif operation == \"subtract\":\n        return a - b\n",
                    "collected_at": "2026-01-01T00:00:00Z",
                    "status": "success",
                    "truncated": False,
                    "redacted": False,
                }
            ],
        )

        assert len(proposal["files"]) == 1
        assert proposal["files"][0]["path"] == "src/main.py"
        assert proposal["files"][0]["op"] == "write"
        assert proposal["files"][0]["modification_type"] == "write"
        assert proposal["files"][0]["root_cause"] == "Null pointer dereference."
        assert proposal["files"][0]["evidence"] == ["ev-1"]
        assert proposal["files"][0]["proposed_content"] == "print('fixed')"


async def test_build_plan_device_mode_different_technologies():
    """Device-mode build_plan() works with different technology contexts
    without calculator-specific assumptions."""
    async with AsyncSessionLocal() as db:
        user = await _create_test_user(db)
        device, project = await _create_device_and_project(db, user)

        # Python project findings
        python_findings = [
            _confirmed_finding("src/main.py", "Null pointer.", ["ev-1"]),
        ]
        experience = await _create_device_experience(db, user, project, python_findings)
        plan = await lifecycle_controller.build_plan(
            db, experience=experience, objective="Fix Python bug"
        )
        assert len(plan["steps"]) == 1
        assert plan["steps"][0]["target"] == "src/main.py"

        # Node.js project findings
        node_findings = [
            _confirmed_finding("src/index.js", "Type coercion bug.", ["ev-2"]),
        ]
        experience2 = await _create_device_experience(db, user, project, node_findings)
        plan2 = await lifecycle_controller.build_plan(
            db, experience=experience2, objective="Fix JS bug"
        )
        assert len(plan2["steps"]) == 1
        assert plan2["steps"][0]["target"] == "src/index.js"


async def test_build_plan_device_mode_inspection_only_when_insufficient():
    """Device-mode build_plan() preserves inspection-only behavior when
    there are no confirmed findings but evidence exists."""
    async with AsyncSessionLocal() as db:
        user = await _create_test_user(db)
        device, project = await _create_device_and_project(db, user)
        findings = [
            _finding(
                "CONFIRMED_BUG", "src/main.py", "Confirmed bug.", []
            ),  # No evidence_ids
        ]
        experience = await _create_device_experience(db, user, project, findings)

        plan = await lifecycle_controller.build_plan(
            db, experience=experience, objective="Fix bugs"
        )

        # CONFIRMED_BUG without evidence_ids is excluded by plan_repair()
        assert len(plan["steps"]) == 0
