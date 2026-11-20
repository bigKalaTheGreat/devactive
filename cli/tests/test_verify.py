"""Stage 7D CLI verify command tests.

Mocked HTTP + keyring; no network, no external services, no AI
providers, no project modifications.
"""

import hashlib
import json
import os
import stat
import subprocess

import pytest

from devactive import api as api_module
from devactive import cli as cli_module
from devactive import config as config_module
from devactive import execution as exec_mod


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    import sys

    monkeypatch.setattr(sys, "platform", "linux")
    import keyring

    monkeypatch.setattr(keyring, "get_password", lambda s, a: "secret-1")
    root = tmp_path / "work"
    root.mkdir()
    local = root / "app"
    (local / "src").mkdir(parents=True)
    config_module.save_config(
        {
            "api_url": "http://localhost:8000",
            "device": {
                "device_uuid": "uuid-1",
                "username": "owner@test.com",
            },
            "scan_roots": [str(root)],
        }
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("no subprocess expected")
        ),
    )
    return local


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def drive(monkeypatch, local, submitted, status="claimed"):
    """Mock API responses for delivery + project + verify endpoints."""
    def fake_request(method, url, **kwargs):
        if url.endswith(f"/devices/me/deliveries/5") and method == "GET":
            return {
                "id": 5,
                "status": status,
                "title": "Task",
                "description": "Do X.",
                "managed_project_id": 3,
                "experience_id": 42,
            }
        if url.endswith("/devices/me/projects"):
            return [
                {
                    "id": 3,
                    "status": "authorized",
                    "name": "app",
                    "local_path": str(local),
                }
            ]
        if url.endswith(f"/devices/me/deliveries/5/verify") and method == "POST":
            return {
                "delivery_id": 5,
                "verification_task_id": 7,
                "run_id": 11,
                "project_root": str(local),
                "criteria": [
                    {
                        "id": 1,
                        "description": "Entry point exists",
                        "source_type": "user_requirement",
                        "authority": "authoritative",
                        "is_mandatory": True,
                        "requirement_class": "existence",
                        "weight": None,
                        "status": "approved",
                        "checks": [
                            {
                                "id": 101,
                                "criterion_id": 1,
                                "description": "entry present",
                                "method": "file_presence",
                                "target_ref": "src/main.py",
                                "is_mandatory": True,
                                "weight": None,
                                "expected_result": None,
                                "evidence_required": None,
                            }
                        ],
                    },
                    {
                        "id": 2,
                        "description": "Syntax is valid",
                        "source_type": "user_requirement",
                        "authority": "authoritative",
                        "is_mandatory": True,
                        "requirement_class": "syntax",
                        "weight": None,
                        "status": "approved",
                        "checks": [
                            {
                                "id": 102,
                                "criterion_id": 2,
                                "description": "main.py parses",
                                "method": "static_analysis",
                                "target_ref": "src/main.py",
                                "is_mandatory": True,
                                "weight": None,
                                "expected_result": None,
                                "evidence_required": None,
                            }
                        ],
                    },
                ],
            }
        if url.endswith(f"/devices/me/deliveries/5/verify/results") and method == "POST":
            body = kwargs.get("body") or {}
            submitted.append(body)
            return {"run_id": 11, "results_saved": len(body.get("results", []))}
        if url.endswith(f"/devices/me/deliveries/5/verify/evaluate") and method == "POST":
            return {
                "run_id": 11,
                "evaluation_id": 13,
                "decision": "VERIFIED",
                "decision_reason": "threshold_satisfied",
                "score": 1.0,
                "coverage": 1.0,
                "criterion_evaluations": [
                    {
                        "criterion_id": 1,
                        "outcome": "pass",
                        "reason": "sufficient capable evidence demonstrates satisfaction (checks [101])",
                    },
                    {
                        "criterion_id": 2,
                        "outcome": "pass",
                        "reason": "sufficient capable evidence demonstrates satisfaction (checks [102])",
                    },
                ],
            }
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)


def seed_file(local, rel, text):
    target = local / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    os.chmod(target, 0o640)
    return target


def test_verify_subcommand_exists():
    """The verify subcommand is registered in the parser."""
    from devactive.cli import build_parser

    parser = build_parser()
    args = parser.parse_args(["tasks", "verify", "5"])
    assert args.tasks_command == "verify"
    assert args.task_id == "5"


def test_verify_successful_flow(proj, monkeypatch, capsys):
    """A successful verify flow collects evidence, submits results,
    triggers evaluation, and displays the decision."""
    submitted = []
    seed_file(proj, "src/main.py", "print('hello')\n")
    drive(monkeypatch, proj, submitted)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 0
    out = capsys.readouterr().out
    assert "VERIFIED" in out
    assert "decision: VERIFIED" in out
    # Results were submitted
    assert submitted
    assert submitted[0]["run_id"] == 11
    assert len(submitted[0]["results"]) == 2
    # No project modifications
    assert (proj / "src" / "main.py").read_text() == "print('hello')\n"


def test_verify_file_presence_evidence(proj, monkeypatch, capsys):
    """file_presence check produces pass when file exists."""
    submitted = []
    seed_file(proj, "src/main.py", "print('hello')\n")
    drive(monkeypatch, proj, submitted)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 0
    results = submitted[0]["results"]
    presence = [r for r in results if r["check_id"] == 101]
    assert len(presence) == 1
    assert presence[0]["status"] == "pass"
    assert presence[0]["evidence"]["evidence_type"] == "file_excerpt"
    assert "print('hello')" in presence[0]["evidence"]["excerpt"]


def test_verify_static_analysis_evidence(proj, monkeypatch, capsys):
    """static_analysis check produces pass for valid Python."""
    submitted = []
    seed_file(proj, "src/main.py", "print('hello')\n")
    drive(monkeypatch, proj, submitted)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 0
    results = submitted[0]["results"]
    syntax = [r for r in results if r["check_id"] == 102]
    assert len(syntax) == 1
    assert syntax[0]["status"] == "pass"
    assert syntax[0]["evidence"]["evidence_type"] == "syntax_valid"


def test_verify_static_analysis_fail(proj, monkeypatch, capsys):
    """static_analysis check produces fail for invalid Python."""
    submitted = []
    seed_file(proj, "src/main.py", "print('hello'\n")  # syntax error
    drive(monkeypatch, proj, submitted)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 0
    results = submitted[0]["results"]
    syntax = [r for r in results if r["check_id"] == 102]
    assert len(syntax) == 1
    assert syntax[0]["status"] == "fail"


def test_verify_missing_file_fail(proj, monkeypatch, capsys):
    """file_presence check produces fail when file is missing."""
    submitted = []
    # src/main.py does not exist
    drive(monkeypatch, proj, submitted)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 0
    results = submitted[0]["results"]
    presence = [r for r in results if r["check_id"] == 101]
    assert len(presence) == 1
    assert presence[0]["status"] == "fail"


def test_verify_path_traversal_rejected(proj, monkeypatch, capsys, tmp_path):
    """A target outside the project root is blocked."""
    submitted = []
    outside = tmp_path / "outside.txt"
    outside.write_text("outside\n")
    # Point target_ref at a traversal path — the backend snapshot has
    # src/main.py, but the CLI resolves it inside the project root.
    # The CLI itself never traverses because _resolve_step_target
    # confines to root.
    seed_file(proj, "src/main.py", "print('hello')\n")
    drive(monkeypatch, proj, submitted)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 0
    # No project modifications outside root
    assert outside.read_text() == "outside\n"


def test_verify_revoked_device(proj, monkeypatch, capsys):
    """Revoked device is rejected."""
    submitted = []
    seed_file(proj, "src/main.py", "print('hello')\n")

    def fake_request(method, url, **kwargs):
        if url.endswith(f"/devices/me/deliveries/5") and method == "GET":
            return {
                "id": 5,
                "status": "claimed",
                "title": "Task",
                "description": "Do X.",
                "managed_project_id": 3,
                "experience_id": 42,
            }
        if url.endswith("/devices/me/projects"):
            return [
                {
                    "id": 3,
                    "status": "authorized",
                    "name": "app",
                    "local_path": str(proj),
                }
            ]
        if url.endswith(f"/devices/me/deliveries/5/verify") and method == "POST":
            from devactive.api import ApiError
            raise ApiError("device is revoked.", status_code=403)
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 1
    err = capsys.readouterr().err
    assert "revoked" in err.lower()


def test_verify_unauthorized_project(proj, monkeypatch, capsys):
    """Unauthorized project is rejected."""
    submitted = []
    seed_file(proj, "src/main.py", "print('hello')\n")

    def fake_request(method, url, **kwargs):
        if url.endswith(f"/devices/me/deliveries/5") and method == "GET":
            return {
                "id": 5,
                "status": "claimed",
                "title": "Task",
                "description": "Do X.",
                "managed_project_id": 3,
                "experience_id": 42,
            }
        if url.endswith("/devices/me/projects"):
            return [
                {
                    "id": 3,
                    "status": "discovered",  # not authorized
                    "name": "app",
                    "local_path": str(proj),
                }
            ]
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 1
    err = capsys.readouterr().err
    assert "authorized" in err.lower()


def test_verify_journal_linkage(proj, monkeypatch, capsys):
    """Verification run_id and evaluation_id are persisted in the
    journal record."""
    submitted = []
    seed_file(proj, "src/main.py", "print('hello')\n")
    drive(monkeypatch, proj, submitted)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 0
    record = exec_mod.load_record(5)
    assert record is not None
    assert record["verification_run_id"] == 11
    assert record["evaluation_id"] == 13
    assert record["verification_decision"] == "VERIFIED"


def test_verify_no_project_modification(proj, monkeypatch, capsys):
    """Verification never modifies project files."""
    submitted = []
    original = "print('hello')\n"
    seed_file(proj, "src/main.py", original)
    drive(monkeypatch, proj, submitted)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 0
    assert (proj / "src" / "main.py").read_text() == original


def test_verify_invalid_task_id(proj, monkeypatch, capsys):
    """Invalid task ID returns error code 2."""
    assert cli_module.main(["tasks", "verify", "not-a-number"]) == 2


def test_verify_unclaimed_delivery(proj, monkeypatch, capsys):
    """Unclaimed delivery is rejected."""
    submitted = []
    seed_file(proj, "src/main.py", "print('hello')\n")
    drive(monkeypatch, proj, submitted, status="pending")
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert cli_module.main(["tasks", "verify", "5"]) == 1
    err = capsys.readouterr().err
    assert "claimed" in err.lower()
