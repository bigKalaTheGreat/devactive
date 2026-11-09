"""Instruction bundle contract tests (Stage 3.6E, no DB required)."""

from types import SimpleNamespace

import pytest

from app.api.routes.deliveries import _shape
from app.devices.instructions import (
    instruction_envelope,
    render_bundle,
)


def make_experience(**over):
    plan = {
        "objective": "Fix the login bug",
        "plan": {
            "project_root": "/srv/app",
            "objective": "Fix the login bug",
            "priority": "high",
            "step_count": 3,
            "steps": [
                {
                    "order": 1,
                    "action": "inspect_source",
                    "target": "src/auth/login.py",
                    "reason": "Login handler lives here.",
                    "priority": "high",
                    "evidence": ["task_requirement"],
                },
                {
                    "order": 2,
                    "action": "review_structure",
                    "target": "src/auth",
                    "reason": "Check module layout.",
                    "priority": "medium",
                    "evidence": ["code_hotspot"],
                },
                {
                    "order": 3,
                    "action": "inspect_dependency",
                    "target": "",
                    "reason": "Confirm token library.",
                    "priority": "medium",
                    "evidence": ["dependency_issue"],
                },
            ],
            "warnings": [],
        },
        "issue_count": 2,
    }
    base = {
        "id": 42,
        "title": "Fix login",
        "plan": plan,
        "investigation": {"requirements": ["Login must succeed."]},
    }
    base.update(over)
    return SimpleNamespace(**base)


def test_ready_bundle_provenance_and_shape():
    env = instruction_envelope(make_experience())
    assert env["status"] == "ready"
    bundle = env["bundle"]
    assert bundle["schema_version"] == "1"
    assert bundle["experience_id"] == 42
    assert bundle["objective"] == "Fix the login bug"
    assert bundle["requirements"] == ["Login must succeed."]
    steps = bundle["steps"]
    assert [s["id"] for s in steps] == ["step-1", "step-2", "step-3"]
    assert [s["order"] for s in steps] == [1, 2, 3]
    assert steps[0]["kind"] == "inspect_source"
    assert steps[0]["path"] == "src/auth/login.py"
    assert steps[2]["path"] is None
    assert steps[1]["depends_on"] == ["step-1"]
    assert steps[0]["depends_on"] == []
    assert all(s["expected_outcome"] for s in steps)


def test_no_plan_is_unavailable_not_partial():
    env = instruction_envelope(make_experience(plan=None))
    assert env == {
        "status": "unavailable",
        "bundle": None,
        "reason": "No task plan is linked to this task.",
    }


def test_unsupported_action_rejects_whole_bundle():
    exp = make_experience()
    exp.plan["plan"]["steps"][1]["action"] = "run_shell"
    env = instruction_envelope(exp)
    assert env["status"] == "unavailable"
    assert env["bundle"] is None
    assert "run_shell" in env["reason"]


@pytest.mark.parametrize(
    "target", ["../secret", "/etc/passwd", "C:\\win\\x", "a\x00b"]
)
def test_unsafe_paths_rejected(target):
    exp = make_experience()
    exp.plan["plan"]["steps"][0]["target"] = target
    env = instruction_envelope(exp)
    assert env["status"] == "unavailable"
    assert env["bundle"] is None


def test_oversized_and_malformed_rejected():
    exp = make_experience()
    exp.plan["plan"]["steps"] = [
        {
            "order": i + 1,
            "action": "inspect_source",
            "target": "a.py",
            "reason": "r",
        }
        for i in range(51)
    ]
    assert instruction_envelope(exp)["status"] == "unavailable"

    exp = make_experience()
    exp.plan["plan"]["steps"][0]["reason"] = "x" * 501
    assert instruction_envelope(exp)["status"] == "unavailable"

    exp = make_experience()
    exp.investigation = {"requirements": ["x" * 501]}
    assert instruction_envelope(exp)["status"] == "unavailable"

    exp = make_experience()
    exp.investigation = {"requirements": "not-a-list"}
    assert instruction_envelope(exp)["status"] == "unavailable"

    exp = make_experience()
    exp.plan["plan"]["steps"] = "not-a-list"
    assert instruction_envelope(exp)["status"] == "unavailable"

    exp = make_experience()
    exp.plan["plan"]["steps"][1]["order"] = 99
    assert instruction_envelope(exp)["status"] == "unavailable"

    # Garbage never raises and never yields partial steps.
    for bad in (None, "x", 42, {"plan": None}):
        env = instruction_envelope(make_experience(plan=bad))
        assert env["status"] == "unavailable"
        assert "bundle" in env and env["bundle"] is None


def test_secrets_redacted_not_dropped():
    exp = make_experience()
    exp.plan["plan"]["steps"][0]["reason"] = "Check api_key=TOPSECRET1"
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert "TOPSECRET1" not in env["bundle"]["steps"][0]["detail"]
    assert "***" in env["bundle"]["steps"][0]["detail"]


def test_render_bundle_raises_typed_error():
    from app.devices.instructions import InstructionError

    with pytest.raises(InstructionError):
        render_bundle(make_experience(plan=None))


def test_delivery_shape_carries_instructions():
    delivery = SimpleNamespace(
        id=7,
        experience_id=42,
        managed_project_id=3,
        device_id=9,
        status="pending",
        cancel_reason=None,
        claimed_at=None,
        delivered_at=None,
        claim_count=0,
        created_at=__import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        ),
        expires_at=__import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        ),
    )
    brief = {
        "title": "Fix login",
        "description": "Do X.",
        "instructions": instruction_envelope(make_experience()),
    }
    shaped = _shape(delivery, brief)
    assert shaped["instructions"]["status"] == "ready"
    assert shaped["instructions"]["bundle"]["experience_id"] == 42
    # Legacy briefs without the key stay compatible.
    legacy = _shape(delivery, {"title": "t", "description": "d"})
    assert legacy["instructions"] is None
    assert legacy["title"] == "t"
