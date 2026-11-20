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
        "investigation": {
            "requirements": [
                {
                    "description": "Login must succeed.",
                    "status": "approved",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                }
            ]
        },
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
    exp.investigation = {
        "requirements": [
            {
                "description": "x" * 501,
                "status": "approved",
                "authority": "authoritative",
                "source_type": "user_requirement",
            }
        ]
    }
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


# -------------------------------------------------------------------
# Initial inspection bundle (device mode, no remediation plan yet)
# -------------------------------------------------------------------


def make_device_experience(**over):
    """Device-mode experience without a plan but with approved requirements."""
    base = {
        "id": 99,
        "title": "Fix the login bug",
        "plan": None,
        "investigation": {
            "requirements": [
                {
                    "description": "entry point exists",
                    "status": "approved",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                },
                {
                    "description": "api_key=SECRET must be redacted",
                    "status": "approved",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                },
            ]
        },
        "evidence": {"execution_mode": "device"},
    }
    base.update(over)
    return SimpleNamespace(**base)


def test_device_mode_initial_inspection_bundle_is_ready():
    env = instruction_envelope(make_device_experience())
    assert env["status"] == "ready", env.get("reason")
    bundle = env["bundle"]
    assert bundle["schema_version"] == "1"
    assert bundle["experience_id"] == 99
    assert bundle["objective"] == "Fix the login bug"
    assert bundle["requirements"] == [
        "entry point exists",
        "api_key=*** must be redacted",
    ]


def test_device_initial_bundle_has_valid_supported_steps():
    env = instruction_envelope(make_device_experience())
    assert env["status"] == "ready"
    steps = env["bundle"]["steps"]
    assert len(steps) == 2
    assert [s["id"] for s in steps] == ["step-1", "step-2"]
    assert [s["order"] for s in steps] == [1, 2]
    assert steps[0]["kind"] == "review_structure"
    assert steps[0]["path"] == "."
    assert steps[0]["depends_on"] == []
    assert steps[1]["kind"] == "inspect_dependency"
    assert steps[1]["path"] == "."
    assert steps[1]["depends_on"] == ["step-1"]
    assert all(s["expected_outcome"] for s in steps)
    assert all(s["detail"] for s in steps)


def test_device_initial_bundle_works_when_plan_is_none():
    exp = make_device_experience(plan=None)
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"] is not None


def test_device_initial_bundle_renders_stored_requirements():
    exp = make_device_experience(
        investigation={
            "requirements": [
                {
                    "description": "approved requirement",
                    "status": "approved",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                },
                {
                    "description": "another approved requirement",
                    "status": "approved",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                },
            ]
        }
    )
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == [
        "approved requirement",
        "another approved requirement",
    ]


def test_cloud_task_without_plan_still_unavailable():
    exp = SimpleNamespace(
        id=7,
        title="Cloud task",
        plan=None,
        investigation=None,
        evidence={"execution_mode": "backend"},
    )
    env = instruction_envelope(exp)
    assert env["status"] == "unavailable"
    assert env["bundle"] is None
    assert "No task plan is linked to this task." in env["reason"]


def test_device_initial_bundle_redacts_secrets_in_objective():
    exp = make_device_experience(title="Fix api_key=LEAKED bug")
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert "LEAKED" not in env["bundle"]["objective"]
    assert "***" in env["bundle"]["objective"]


def test_device_initial_bundle_empty_requirements_still_ready():
    exp = make_device_experience(investigation={"requirements": []})
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == []
    assert len(env["bundle"]["steps"]) == 2


def test_device_initial_bundle_excludes_unapproved_authoritative():
    exp = make_device_experience(
        investigation={
            "requirements": [
                {
                    "description": "awaiting owner approval",
                    "status": "proposed",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                }
            ]
        }
    )
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == []


def test_device_initial_bundle_includes_approved_authoritative():
    exp = make_device_experience(
        investigation={
            "requirements": [
                {
                    "description": "entry point exists",
                    "status": "approved",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                }
            ]
        }
    )
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == ["entry point exists"]


def test_device_initial_bundle_excludes_proposed():
    exp = make_device_experience(
        investigation={
            "requirements": [
                {
                    "description": "proposed criterion",
                    "status": "proposed",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                }
            ]
        }
    )
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == []


def test_device_initial_bundle_excludes_superseded():
    exp = make_device_experience(
        investigation={
            "requirements": [
                {
                    "description": "superseded criterion",
                    "status": "superseded",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                }
            ]
        }
    )
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == []


def test_device_initial_bundle_excludes_rejected():
    exp = make_device_experience(
        investigation={
            "requirements": [
                {
                    "description": "rejected criterion",
                    "status": "rejected",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                }
            ]
        }
    )
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == []


def test_device_initial_bundle_mixed_statuses_only_approved():
    exp = make_device_experience(
        investigation={
            "requirements": [
                {
                    "description": "approved one",
                    "status": "approved",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                },
                {
                    "description": "proposed one",
                    "status": "proposed",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                },
                {
                    "description": "superseded one",
                    "status": "superseded",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                },
            ]
        }
    )
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == ["approved one"]


def test_device_initial_bundle_excludes_legacy_string_entries():
    exp = make_device_experience(
        investigation={
            "requirements": [
                "legacy string requirement",
                "another legacy string",
            ]
        }
    )
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == []


def test_device_initial_bundle_excludes_missing_status_metadata():
    exp = make_device_experience(
        investigation={
            "requirements": [
                {
                    "description": "no status field",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                }
            ]
        }
    )
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == []


def test_device_initial_bundle_excludes_non_dict_entries():
    exp = make_device_experience(
        investigation={
            "requirements": [
                42,
                None,
                "bare string",
                {
                    "description": "approved dict entry",
                    "status": "approved",
                    "authority": "authoritative",
                    "source_type": "user_requirement",
                },
            ]
        }
    )
    env = instruction_envelope(exp)
    assert env["status"] == "ready"
    assert env["bundle"]["requirements"] == ["approved dict entry"]


def test_render_bundle_device_mode_no_plan_returns_ready():
    from app.devices.instructions import render_bundle

    exp = make_device_experience()
    bundle = render_bundle(exp)
    assert bundle.schema_version == "1"
    assert len(bundle.steps) == 2
    assert bundle.steps[0].kind == "review_structure"
    assert bundle.steps[1].kind == "inspect_dependency"
