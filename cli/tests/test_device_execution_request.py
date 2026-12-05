"""Focused tests for the authorized M3 device execution bridge."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from devactive import api as api_module
from devactive import cli as cli_module
from devactive import execution as exec_mod


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _request(original: bytes, proposed: bytes) -> dict:
    operation = {
        "order": 0,
        "op": "write",
        "target": "src/example.txt",
        "source_hash": _sha(original),
        "proposed_hash": _sha(proposed),
        "proposed_content": proposed.decode("utf-8"),
        "mode": 0o644,
    }
    request = {
        "request_id": "a" * 48,
        "nonce": "b" * 48,
        "state": "issued",
        "correction_run_id": 41,
        "execution_attempt_id": 51,
        "user_id": 61,
        "device_id": 71,
        "managed_project_id": 3,
        "delivery_id": 5,
        "review_id": 81,
        "reviewer_user_id": 91,
        "plan_digest": "1" * 64,
        "proposal_digest": "2" * 64,
        "source_state_fingerprint": "3" * 64,
        "operations": [operation],
        "target_paths": [operation["target"]],
        "allowed_operation_types": ["write"],
        "source_hashes": {operation["target"]: _sha(original)},
        "proposed_hashes": {operation["target"]: _sha(proposed)},
        "verification_criteria_snapshot": {"criteria": []},
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (
            datetime.now(timezone.utc) + timedelta(hours=12)
        ).isoformat(),
        "execution_budget_seconds": 300,
        "publish_disabled": True,
    }
    request["request_digest"] = exec_mod.execution_request_digest(request)
    return request


def test_execution_request_api_calls_use_device_credentials(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs["headers"]))
        return {"request_id": "a" * 48}

    monkeypatch.setattr(api_module, "_request", fake_request)
    api_module.get_execution_request(
        "https://api.example.test", "device-uuid", "device-secret", 5
    )
    api_module.start_execution_request(
        "https://api.example.test", "device-uuid", "device-secret", "a" * 48
    )
    api_module.submit_execution_request_report(
        "https://api.example.test",
        "device-uuid",
        "device-secret",
        "a" * 48,
        {"state": "completed"},
    )

    assert [call[0] for call in calls] == ["GET", "POST", "POST"]
    assert all(
        call[2]
        == {
            "X-Device-UUID": "device-uuid",
            "X-Device-Secret": "device-secret",
        }
        for call in calls
    )
    assert "include_status=true" in calls[0][1]


def test_modified_proposal_content_is_rejected(tmp_path):
    root = tmp_path / "project"
    source = root / "src"
    source.mkdir(parents=True)
    (source / "example.txt").write_bytes(b"before\n")
    request = _request(b"before\n", b"after\n")
    request["operations"][0]["proposed_content"] = "tampered\n"

    with pytest.raises(exec_mod.ExecutionError, match="content hash mismatch"):
        cli_module._execution_request_entries(
            exec_mod, str(root), request
        )


def test_request_digest_tampering_is_rejected(tmp_path):
    root = tmp_path / "project"
    source = root / "src"
    source.mkdir(parents=True)
    (source / "example.txt").write_bytes(b"before\n")
    request = _request(b"before\n", b"after\n")
    request["operations"][0]["target"] = "src/other.txt"

    with pytest.raises(exec_mod.ExecutionError, match="digest"):
        cli_module._execution_request_entries(
            exec_mod, str(root), request
        )


def test_execution_diff_shows_full_proposed_content():
    original = b"before\n"
    proposed = ("x" * 7000 + "\n").encode()

    diff = cli_module._render_full_execution_diff(
        "src/example.txt", original, proposed
    )

    assert "x" * 7000 in diff
    assert "truncated" not in diff


def test_checkout_lock_refuses_a_second_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(
        exec_mod, "config_dir", lambda: str(tmp_path / "config")
    )
    root = tmp_path / "project"
    root.mkdir()

    with exec_mod.checkout_lock(str(root)):
        with pytest.raises(exec_mod.ExecutionError, match="checkout"):
            with exec_mod.checkout_lock(str(root)):
                pass


@pytest.mark.parametrize("fail_write", [False, True])
def test_cli_executes_only_approved_manifest_and_reports_outcome(
    tmp_path, monkeypatch, capsys, fail_write
):
    root = tmp_path / "project"
    source = root / "src"
    source.mkdir(parents=True)
    target = source / "example.txt"
    target.write_bytes(b"before\n")
    unrelated = source / "unapproved.txt"
    unrelated.write_bytes(b"leave unchanged\n")
    config_dir = tmp_path / "config"
    monkeypatch.setattr(exec_mod, "config_dir", lambda: str(config_dir))

    request = _request(b"before\n", b"approved change\n")
    monkeypatch.setattr(
        api_module,
        "get_execution_request",
        lambda *_args, **_kwargs: request,
    )
    monkeypatch.setattr(
        api_module,
        "get_delivery",
        lambda *_args, **_kwargs: {
            "id": 5,
            "status": "delivered",
            "managed_project_id": 3,
        },
    )
    monkeypatch.setattr(
        exec_mod,
        "fetch_authorized_project",
        lambda *_args, **_kwargs: {
            "id": 3,
            "status": "authorized",
            "local_path": str(root),
        },
    )
    starts = []
    monkeypatch.setattr(
        api_module,
        "start_execution_request",
        lambda *_args, **_kwargs: starts.append(True)
        or {
            "state": "executing",
            "duplicate": False,
            "request_id": "a" * 48,
            "execution_attempt_id": 51,
            "managed_project_id": 3,
            "delivery_id": 5,
            "proposal_digest": "2" * 64,
        },
    )
    reports = []
    monkeypatch.setattr(
        api_module,
        "submit_execution_request_report",
        lambda _url, _uuid, _secret, _id, report: reports.append(report)
        or {"duplicate": False, "request_id": "a" * 48},
    )
    monkeypatch.setattr(
        cli_module,
        "cmd_tasks_verify",
        lambda _task_id: 0,
    )
    cli_config = {
        "api_url": "https://api.example.test",
        "scan_roots": [str(tmp_path)],
    }
    monkeypatch.setattr(cli_module, "load_config", lambda: cli_config)
    monkeypatch.setattr(
        cli_module,
        "_require_device",
        lambda _config: ("device-uuid", "device-secret"),
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda _prompt: f"APPLY 5 {'2' * 64}",
    )
    if fail_write:
        monkeypatch.setattr(
            exec_mod,
            "_write_via_fd",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                OSError("simulated write failure")
            ),
        )

    result = cli_module.cmd_tasks_apply("5")

    assert len(starts) == 1
    assert len(reports) == 1
    assert reports[0]["execution_attempt_id"] == 51
    assert reports[0]["operation_results"][0]["target"] == "src/example.txt"
    assert reports[0]["state"] == ("failed" if fail_write else "completed")
    assert target.read_bytes() == (
        b"before\n" if fail_write else b"approved change\n"
    )
    assert unrelated.read_bytes() == b"leave unchanged\n"
    assert result == (1 if fail_write else 0)
    captured = capsys.readouterr()
    if fail_write:
        assert "execution request reported as failed" in captured.err
    else:
        assert "device report is a claim" in captured.out
