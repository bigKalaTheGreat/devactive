"""Stage 3.6B supervised-execution regression tests (mocked HTTP)."""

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
    local.mkdir()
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
    return local


def fake_server(monkeypatch, local, status="authorized", claimed="claimed"):
    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries/5"):
            return {
                "id": 5,
                "status": claimed,
                "title": "Task",
                "description": "Do X.",
                "managed_project_id": 3,
            }
        if url.endswith("/devices/me/projects"):
            return [
                {
                    "id": 3,
                    "status": status,
                    "name": "app",
                    "local_path": str(local),
                }
            ]
        if url.endswith("/devices/me/deliveries/5/executions"):
            return {"id": 9, "delivery_id": 5, "duplicate": False}
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)


def run_exec(monkeypatch, answer="APPROVE 5"):
    monkeypatch.setattr("builtins.input", lambda prompt="": answer)
    return cli_module.main(["tasks", "exec", "5"])


def journal_path():
    return os.path.join(exec_mod.journal_dir(), "5.json")


def test_exec_completes_snapshot(proj, monkeypatch, capsys):
    fake_server(monkeypatch, proj)
    assert run_exec(monkeypatch) == 0
    assert "snapshot done" in capsys.readouterr().out
    with open(journal_path()) as fh:
        assert json.load(fh)["state"] == "completed"


def test_traversal_rejected(proj, monkeypatch, capsys, tmp_path):
    outside = tmp_path / "evil"
    outside.mkdir()
    fake_server(monkeypatch, outside / ".." / "evil")
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(AssertionError("prompted")),
    )
    assert run_exec(monkeypatch) == 1
    assert "escapes" in capsys.readouterr().err


def test_symlink_escape_rejected(proj, monkeypatch, capsys, tmp_path):
    target = tmp_path / "outside"
    target.mkdir()
    link = proj.parent / "linked"
    link.symlink_to(target, target_is_directory=True)
    fake_server(monkeypatch, link)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(AssertionError("prompted")),
    )
    assert run_exec(monkeypatch) == 1
    assert "escapes" in capsys.readouterr().err


def test_missing_and_not_dir_rejected(proj, monkeypatch, capsys):
    fake_server(monkeypatch, proj / "gone")
    assert run_exec(monkeypatch) == 1
    assert "no longer exists" in capsys.readouterr().err
    f = proj / "file.txt"
    f.write_text("x")
    fake_server(monkeypatch, f)
    assert run_exec(monkeypatch) == 1
    assert "not a directory" in capsys.readouterr().err


def test_revoked_project_rejected(proj, monkeypatch, capsys):
    fake_server(monkeypatch, proj, status="revoked")
    assert run_exec(monkeypatch) == 1
    assert "not authorized" in capsys.readouterr().err


def test_pending_task_refused(proj, monkeypatch, capsys):
    fake_server(monkeypatch, proj, claimed="pending")
    assert run_exec(monkeypatch) == 1
    assert "poll" in capsys.readouterr().err


def test_missing_approval_spawns_nothing(proj, monkeypatch, capsys):
    fake_server(monkeypatch, proj)
    calls = []
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: calls.append((a, k))
    )
    assert run_exec(monkeypatch, answer="yes") == 1
    assert calls == []
    with open(journal_path()) as fh:
        assert json.load(fh)["state"] == "cancelled"


def test_approval_bound_to_exact_delivery(proj, monkeypatch):
    fake_server(monkeypatch, proj)
    assert run_exec(monkeypatch, answer="APPROVE 6") == 1
    with open(journal_path()) as fh:
        assert json.load(fh)["state"] == "cancelled"


def test_duplicate_active_refused(proj, monkeypatch, capsys):
    fake_server(monkeypatch, proj)
    rec = exec_mod._blank_record(5, 3)
    rec = exec_mod.transition(rec, "awaiting_approval")
    rec = exec_mod.transition(rec, "approved")
    exec_mod.save_record(rec)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(AssertionError("prompted")),
    )
    assert run_exec(monkeypatch) == 1
    assert "duplicate" in capsys.readouterr().err


def test_timeout_and_output_limits(proj, monkeypatch):
    fake_server(monkeypatch, proj)

    def fake_run(*a, **k):
        assert k.get("cwd") == str(proj)
        raise subprocess.TimeoutExpired(cmd="git", timeout=30)

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert run_exec(monkeypatch) == 1
    with open(journal_path()) as fh:
        data = json.load(fh)
    assert data["state"] == "failed"
    assert "timeout" in (data["reason"] or "")


def test_output_truncated_and_redacted(proj, monkeypatch):
    class Proc:
        returncode = 0
        stdout = "ok api_key=SUPERSECRET123\n" + "x" * 20000

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Proc())
    out = exec_mod.run_confined_step(root=str(proj), step="git-status")
    assert out["truncated"] is True
    assert len(out["output"]) <= exec_mod.OUTPUT_LIMIT
    assert "SUPERSECRET123" not in out["output"]
    assert "abc.def.ghi" not in exec_mod.redact_secrets("Bearer abc.def.ghi")


def test_unknown_step_refused():
    with pytest.raises(exec_mod.ExecutionError):
        exec_mod.run_confined_step(root="/tmp", step="rm -rf /")


def test_cancel_during_run(proj, monkeypatch):
    fake_server(monkeypatch, proj)

    def fake_run(*a, **k):
        raise KeyboardInterrupt()

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert run_exec(monkeypatch) == 1
    with open(journal_path()) as fh:
        assert json.load(fh)["state"] == "cancelled"


def test_interrupted_requires_fresh_approval(proj, monkeypatch, capsys):
    fake_server(monkeypatch, proj)
    rec = exec_mod._blank_record(5, 3)
    for to_state in ("awaiting_approval", "approved", "executing"):
        rec = exec_mod.transition(rec, to_state)
    exec_mod.save_record(rec)
    from types import SimpleNamespace

    calls = []

    def fake_run(*a, **k):
        calls.append(1)
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    # Declined approval: marked interrupted, nothing replayed.
    assert run_exec(monkeypatch, answer="no") == 1
    assert calls == []
    with open(journal_path()) as fh:
        data = json.load(fh)
    assert data["state"] == "cancelled"
    kinds = [h["to"] for h in data["history"]]
    assert "interrupted" in kinds
    # Fresh approval executes exactly once.
    assert run_exec(monkeypatch) == 0
    with open(journal_path()) as fh:
        assert json.load(fh)["state"] == "completed"


def test_journal_corruption_quarantined(proj, monkeypatch, capsys):
    fake_server(monkeypatch, proj)
    path = journal_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write("{not json")
    assert run_exec(monkeypatch) == 0
    assert "snapshot done" in capsys.readouterr().out
    leftovers = [
        f
        for f in os.listdir(os.path.dirname(path))
        if f.startswith("5.json.corrupt-")
    ]
    assert len(leftovers) == 1


def test_journal_permissions(proj, monkeypatch):
    fake_server(monkeypatch, proj)
    assert run_exec(monkeypatch) == 0
    assert stat.S_IMODE(os.stat(journal_path()).st_mode) == 0o600
    assert (
        stat.S_IMODE(os.stat(os.path.dirname(journal_path())).st_mode)
        == 0o700
    )
    with open(journal_path()) as fh:
        data = json.load(fh)
    assert "secret" not in json.dumps(data).lower()


def test_illegal_transition_rejected():
    rec = exec_mod._blank_record(5, 3)
    with pytest.raises(exec_mod.ExecutionError):
        exec_mod.transition(rec, "completed")
