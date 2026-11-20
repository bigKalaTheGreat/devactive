"""Stage 1 CLI investigate command tests.

Mocked HTTP + keyring; no network, no external services, no AI providers.
"""

import json
import os
import sys

import pytest

from devactive import api as api_module
from devactive import cli as cli_module
from devactive import config as config_module
from devactive.api import ApiError
from devactive import execution as execution_module


@pytest.fixture()
def logged_in(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(sys, "platform", "linux")
    import keyring

    monkeypatch.setattr(keyring, "get_password", lambda s, a: "secret-1")
    config_module.save_config(
        {
            "api_url": "http://localhost:8000",
            "device": {
                "device_uuid": "uuid-1",
                "username": "owner@test.com",
            },
            "scan_roots": [str(tmp_path)],
        }
    )
    return tmp_path


def _make_project_root(tmp_path, name="myproj"):
    """Create a temp project root with a marker file."""
    root = tmp_path / name
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "myproj"\n', encoding="utf-8")
    (root / "package.json").write_text('{"name": "myproj"}\n', encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "main.py").write_text('print("hello")\n', encoding="utf-8")
    return str(root)


def _fake_investigate_reason(responses):
    """Build a fake _request that returns sequential investigate responses."""
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("body")))
        if url.endswith("/devices/me/investigate"):
            investigate_calls = [c for c in calls if c[1].endswith("/devices/me/investigate")]
            idx = min(len(investigate_calls) - 1, len(responses) - 1)
            return responses[idx]
        if url.endswith("/devices/me/projects"):
            return [
                {
                    "id": 7,
                    "name": "myproj",
                    "device_uuid": "uuid-1",
                    "local_path": str(tmp_path_for_project[0]),
                    "status": "authorized",
                }
            ]
        raise AssertionError(f"unexpected {method} {url}")

    return fake_request, calls


tmp_path_for_project = [None]


def test_investigate_subcommand_exists():
    """The investigate subcommand is registered in the parser."""
    from devactive.cli import build_parser
    parser = build_parser()
    # Parse just to verify the subcommand is accepted
    ns = parser.parse_args(["investigate", "Identify all programming languages"])
    assert ns.command == "investigate"
    assert ns.objective == "Identify all programming languages"


def test_investigate_not_logged_in(logged_in, monkeypatch, capsys):
    """Fails closed when not logged in."""
    import keyring
    monkeypatch.setattr(keyring, "get_password", lambda s, a: None)
    assert cli_module.main(["investigate", "Identify languages"]) == 1
    out = capsys.readouterr().err
    assert "not logged in" in out


def test_investigate_no_scan_roots(tmp_path, monkeypatch, capsys):
    """Fails closed when no scan directories configured."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(sys, "platform", "linux")
    import keyring
    monkeypatch.setattr(keyring, "get_password", lambda s, a: "secret-1")
    config_module.save_config(
        {
            "api_url": "http://localhost:8000",
            "device": {
                "device_uuid": "uuid-1",
                "username": "owner@test.com",
            },
            "scan_roots": [],
        }
    )
    assert cli_module.main(["investigate", "Identify languages"]) == 1
    out = capsys.readouterr().err
    assert "no scan directories" in out


def test_investigate_no_project_detected(logged_in, monkeypatch, capsys, tmp_path):
    """Fails when CWD is not inside a detected project."""
    # Create a directory without markers
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    monkeypatch.chdir(empty_dir)
    assert cli_module.main(["investigate", "Identify languages"]) == 1
    out = capsys.readouterr().err
    assert "no project detected" in out


def test_investigate_out_of_scan_root(logged_in, monkeypatch, capsys, tmp_path):
    """Fails when project root is outside configured scan roots."""
    # Project root is /tmp/outside, scan root is tmp_path
    outside = tmp_path / "outside_proj"
    outside.mkdir()
    (outside / "pyproject.toml").write_text('[project]\nname = "out"\n', encoding="utf-8")
    monkeypatch.chdir(outside)
    # scan_roots is tmp_path, but project is at tmp_path/outside_proj which IS inside tmp_path
    # So let's make scan_roots something else
    config = config_module.load_config()
    config["scan_roots"] = [str(tmp_path / "other")]
    config_module.save_config(config)
    assert cli_module.main(["investigate", "Identify languages"]) == 1
    out = capsys.readouterr().err
    assert "scan roots" in out.lower() or "not within" in out.lower()


def test_investigate_unauthorized_project(logged_in, monkeypatch, capsys, tmp_path):
    """Fails when no authorized project matches the local project."""
    root = _make_project_root(tmp_path)
    monkeypatch.chdir(root)
    tmp_path_for_project[0] = root

    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/projects"):
            return [
                {
                    "id": 7,
                    "name": "myproj",
                    "device_uuid": "uuid-1",
                    "local_path": str(root),
                    "status": "discovered",  # not authorized!
                }
            ]
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["investigate", "Identify languages"]) == 1
    out = capsys.readouterr().err
    assert "not authorized" in out.lower() or "authorized" in out.lower()


def test_investigate_success_sufficient_evidence(logged_in, monkeypatch, capsys, tmp_path):
    """Happy path: backend returns sufficient findings."""
    root = _make_project_root(tmp_path)
    monkeypatch.chdir(root)
    tmp_path_for_project[0] = root

    responses = [
        {
            "status": "sufficient",
            "iteration": 1,
            "findings": [
                {
                    "classification": "NO_CONFIRMED_PROBLEM",
                    "confidence": 0.9,
                    "path": None,
                    "message": "Project uses Python and Node.js based on manifests.",
                    "evidence_ids": ["1", "2"],
                    "status": "finding",
                }
            ],
            "next_inspections": [],
        }
    ]
    fake_request, calls = _fake_investigate_reason(responses)
    monkeypatch.setattr(api_module, "_request", fake_request)

    assert cli_module.main(["investigate", "Identify all programming languages"]) == 0
    out = capsys.readouterr().out
    assert "Investigation:" in out
    assert "NO_CONFIRMED_PROBLEM" in out or "languages" in out.lower()
    # Verify the investigate endpoint was called
    investigate_calls = [c for c in calls if c[1].endswith("/devices/me/investigate")]
    assert len(investigate_calls) == 1
    body = investigate_calls[0][2]
    assert body["objective"] == "Identify all programming languages"
    assert body["managed_project_id"] == 7
    assert len(body["evidence"]) == 2  # initial review_structure + inspect_dependency


def test_investigate_additional_inspection_roundtrip(logged_in, monkeypatch, capsys, tmp_path):
    """Backend requests one more inspection, CLI executes it, then returns findings."""
    root = _make_project_root(tmp_path)
    monkeypatch.chdir(root)
    tmp_path_for_project[0] = root

    responses = [
        {
            "status": "continue",
            "iteration": 1,
            "findings": [],
            "next_inspections": [
                {
                    "kind": "inspect_source",
                    "path": "src/main.py",
                    "depends_on": ["1"],
                    "cost": {"time_s": 5, "max_bytes": 10000},
                    "reason": "Read the main source file to identify language.",
                }
            ],
        },
        {
            "status": "sufficient",
            "iteration": 2,
            "findings": [
                {
                    "classification": "NO_CONFIRMED_PROBLEM",
                    "confidence": 0.85,
                    "path": "src/main.py",
                    "message": "Source file is Python.",
                    "evidence_ids": ["1", "2", "3"],
                    "status": "finding",
                }
            ],
            "next_inspections": [],
        }
    ]
    fake_request, calls = _fake_investigate_reason(responses)
    monkeypatch.setattr(api_module, "_request", fake_request)

    assert cli_module.main(["investigate", "Identify all programming languages"]) == 0
    out = capsys.readouterr().out
    assert "Source file is Python" in out or "NO_CONFIRMED_PROBLEM" in out

    # Verify two investigate calls were made
    investigate_calls = [c for c in calls if c[1].endswith("/devices/me/investigate")]
    assert len(investigate_calls) == 2
    # Second call should include the new evidence from inspect_source
    second_body = investigate_calls[1][2]
    assert len(second_body["evidence"]) == 3  # initial 2 + new inspection


def test_investigate_path_traversal_rejected(logged_in, monkeypatch, capsys, tmp_path):
    """Backend requesting a traversal path is rejected by CLI validation."""
    root = _make_project_root(tmp_path)
    monkeypatch.chdir(root)
    tmp_path_for_project[0] = root

    responses = [
        {
            "status": "continue",
            "iteration": 1,
            "findings": [],
            "next_inspections": [
                {
                    "kind": "inspect_source",
                    "path": "../../etc/passwd",
                    "depends_on": ["1"],
                    "cost": {"time_s": 5, "max_bytes": 10000},
                    "reason": "Read system file.",
                }
            ],
        },
        {
            "status": "insufficient",
            "iteration": 2,
            "findings": [],
            "next_inspections": [],
        }
    ]
    fake_request, calls = _fake_investigate_reason(responses)
    monkeypatch.setattr(api_module, "_request", fake_request)

    assert cli_module.main(["investigate", "Identify languages"]) == 1
    out = capsys.readouterr().err
    assert "insufficient" in out.lower()


def test_investigate_secret_redaction(logged_in, monkeypatch, capsys, tmp_path):
    """Secrets in evidence excerpts are redacted before sending to backend."""
    root = _make_project_root(tmp_path)
    # Write a file with a secret
    from pathlib import Path
    (Path(root) / "config.py").write_text('API_KEY = "sk-live-1234567890"\n', encoding="utf-8")
    monkeypatch.chdir(root)
    tmp_path_for_project[0] = root

    captured_bodies = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/investigate"):
            captured_bodies.append(kwargs.get("body"))
            return {
                "status": "sufficient",
                "iteration": 1,
                "findings": [],
                "next_inspections": [],
            }
        if url.endswith("/devices/me/projects"):
            return [
                {
                    "id": 7,
                    "name": "myproj",
                    "device_uuid": "uuid-1",
                    "local_path": str(root),
                    "status": "authorized",
                }
            ]
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["investigate", "Check config"]) == 0

    # Verify the secret was redacted in the evidence sent to backend
    assert len(captured_bodies) == 1
    evidence = captured_bodies[0]["evidence"]
    for ev in evidence:
        assert "sk-live-1234567890" not in ev.get("excerpt", ""), f"Secret not redacted: {ev.get('excerpt')}"


def test_investigate_provider_error(logged_in, monkeypatch, capsys, tmp_path):
    """Backend provider error results in failed status."""
    root = _make_project_root(tmp_path)
    monkeypatch.chdir(root)
    tmp_path_for_project[0] = root

    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/projects"):
            return [
                {
                    "id": 7,
                    "name": "myproj",
                    "device_uuid": "uuid-1",
                    "local_path": str(root),
                    "status": "authorized",
                }
            ]
        if url.endswith("/devices/me/investigate"):
            return {"status": "failed", "iteration": 1, "findings": [], "next_inspections": []}
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["investigate", "Identify languages"]) == 1
    out = capsys.readouterr().err
    assert "failed" in out.lower()


def test_investigate_malformed_backend_response(logged_in, monkeypatch, capsys, tmp_path):
    """Malformed backend response is handled gracefully."""
    root = _make_project_root(tmp_path)
    monkeypatch.chdir(root)
    tmp_path_for_project[0] = root

    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/projects"):
            return [
                {
                    "id": 7,
                    "name": "myproj",
                    "device_uuid": "uuid-1",
                    "local_path": str(root),
                    "status": "authorized",
                }
            ]
        if url.endswith("/devices/me/investigate"):
            return "not a dict"
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["investigate", "Identify languages"]) == 1


def test_investigate_max_iterations_termination(logged_in, monkeypatch, capsys, tmp_path):
    """Investigation terminates after max iterations with insufficient status."""
    root = _make_project_root(tmp_path)
    monkeypatch.chdir(root)
    tmp_path_for_project[0] = root

    # Always return "continue" with inspections - should terminate at max iterations
    responses = []
    for i in range(20):
        responses.append({
            "status": "continue",
            "iteration": i + 1,
            "findings": [],
            "next_inspections": [
                {
                    "kind": "review_structure",
                    "path": ".",
                    "depends_on": [],
                    "cost": {"time_s": 1, "max_bytes": 1000},
                    "reason": "Keep inspecting.",
                }
            ],
        })
    fake_request, _ = _fake_investigate_reason(responses)
    monkeypatch.setattr(api_module, "_request", fake_request)

    assert cli_module.main(["investigate", "Identify languages"]) == 1
    out = capsys.readouterr().err
    assert "insufficient" in out.lower()


def test_validate_inspection_request_rejects_unsafe_path():
    """CLI validation rejects unsafe inspection paths."""
    from devactive.execution import validate_inspection_request
    permitted, reason = validate_inspection_request(
        {"kind": "inspect_source", "path": "../../etc/passwd", "depends_on": [], "cost": {"time_s": 1, "max_bytes": 1000}},
        set(),
        "/tmp/project",
        ["/tmp"],
        120.0,
    )
    assert permitted is False
    assert reason is not None


def test_validate_inspection_request_rejects_unsupported_kind():
    """CLI validation rejects unsupported inspection kinds."""
    from devactive.execution import validate_inspection_request
    permitted, reason = validate_inspection_request(
        {"kind": "run_shell", "path": ".", "depends_on": [], "cost": {"time_s": 1, "max_bytes": 1000}},
        set(),
        "/tmp/project",
        ["/tmp"],
        120.0,
    )
    assert permitted is False
    assert "unsupported" in reason.lower()


def test_validate_inspection_request_rejects_unknown_dependency():
    """CLI validation rejects inspections with unknown dependencies."""
    from devactive.execution import validate_inspection_request
    permitted, reason = validate_inspection_request(
        {"kind": "inspect_source", "path": "src/main.py", "depends_on": ["nonexistent"], "cost": {"time_s": 1, "max_bytes": 1000}},
        {"1", "2"},
        "/tmp/project",
        ["/tmp"],
        120.0,
    )
    assert permitted is False
    assert "dependency" in reason.lower()


def test_collect_initial_evidence_returns_two_items():
    """Initial evidence collection returns review_structure and inspect_dependency."""
    from devactive.execution import collect_initial_evidence
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "pyproject.toml").write_text('[project]\n', encoding="utf-8")
        evidence = collect_initial_evidence(str(root))
        assert len(evidence) == 2
        kinds = {e["action"] for e in evidence}
        assert "review_structure" in kinds
        assert "inspect_dependency" in kinds
        for e in evidence:
            assert "id" in e
            assert "collected_at" in e
            assert "excerpt" in e
            assert "status" in e