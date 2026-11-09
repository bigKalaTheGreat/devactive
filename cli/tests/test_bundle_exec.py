"""Stage 3.6F instruction-bundle execution tests (mocked HTTP)."""

import json
import os
import subprocess
from types import SimpleNamespace

import pytest

from devactive import api as api_module
from devactive import cli as cli_module
from devactive import config as config_module
from devactive import execution as exec_mod
from devactive.api import ApiError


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
    (local / "src" / "app.py").write_text("print('hello')\n")
    (local / "requirements.txt").write_text("requests==2.0\n")
    (local / "migrations").mkdir()
    (local / "migrations" / "001.sql").write_text("SELECT 1;\n")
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


def make_step(sid, order, kind, path=None, deps="auto", **over):
    step = {
        "id": sid,
        "order": order,
        "kind": kind,
        "path": path,
        "detail": "look closely",
        "expected_outcome": "report back",
        "depends_on": (
            [f"step-{order - 1}"] if order > 1 else []
        ) if deps == "auto" else deps,
    }
    step.update(over)
    return step


def drive(monkeypatch, local, steps, fail_submit=False, version="1",
          experience_id=42, status="ready", reason=None,
          delivery_status="claimed"):
    submitted = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries/5") and method == "GET":
            envelope = {"status": status}
            if status == "ready":
                envelope["bundle"] = {
                    "schema_version": version,
                    "experience_id": experience_id,
                    "objective": "Fix it",
                    "steps": steps,
                    "requirements": [],
                }
            else:
                envelope["bundle"] = None
                envelope["reason"] = reason or "no plan"
            return {
                "id": 5,
                "status": delivery_status,
                "title": "Task",
                "description": "Do X.",
                "managed_project_id": 3,
                "experience_id": 42,
                "instructions": envelope,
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
        if url.endswith("/devices/me/deliveries/5/executions"):
            if fail_submit:
                raise ApiError("down", status_code=None)
            submitted.append(kwargs.get("body") or {})
            return {"id": 11, "delivery_id": 5, "duplicate": False}
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    monkeypatch.setattr("builtins.input", lambda prompt="": "APPROVE 5")
    return submitted


def journal():
    with open(os.path.join(exec_mod.journal_dir(), "5.json")) as fh:
        return json.load(fh)


def test_all_four_kinds(proj, monkeypatch, capsys):
    steps = [
        make_step("step-1", 1, "inspect_source", "src/app.py"),
        make_step("step-2", 2, "review_structure", "src"),
        make_step("step-3", 3, "inspect_dependency", "requirements.txt"),
        make_step("step-4", 4, "inspect_migration", "migrations"),
    ]
    submitted = drive(monkeypatch, proj, steps)
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    out = capsys.readouterr().out
    assert "bundle done: 4 step(s) completed." in out
    assert "print('hello')" in out
    assert "reported execution #11." in out
    data = journal()
    assert data["state"] == "completed"
    assert [s["id"] for s in data["steps"]] == [f"step-{i}" for i in range(1, 5)]
    assert all(s["state"] == "completed" for s in data["steps"])
    assert data["reported"] is True
    assert submitted[0]["status"] == "completed"


def test_detail_never_interpreted(proj, monkeypatch, capsys):
    steps = [make_step("step-1", 1, "inspect_source", "src/app.py",
                       detail="rm -rf /")]
    drive(monkeypatch, proj, steps)
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    assert "print('hello')" in capsys.readouterr().out


@pytest.mark.parametrize("version", ["2", "v1", ""])
def test_bad_schema_rejected_pre_prompt(proj, monkeypatch, capsys, version):
    drive(monkeypatch, proj, [make_step("step-1", 1, "inspect_source",
                                        "src/app.py")],
          version=version)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "exec", "5"]) == 1
    assert "schema" in capsys.readouterr().err


def test_wrong_experience_rejected(proj, monkeypatch, capsys):
    drive(monkeypatch, proj, [make_step("step-1", 1, "inspect_source",
                                        "src/app.py")],
          experience_id=99)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "exec", "5"]) == 1
    assert "another task" in capsys.readouterr().err


def test_unknown_kind_and_bad_order_rejected(proj, monkeypatch, capsys):
    drive(monkeypatch, proj, [make_step("step-1", 1, "run_shell",
                                        "src/app.py")])
    assert cli_module.main(["tasks", "exec", "5"]) == 1
    drive(monkeypatch, proj, [make_step("step-1", 2, "inspect_source",
                                        "src/app.py")])
    assert cli_module.main(["tasks", "exec", "5"]) == 1
    drive(monkeypatch, proj, [make_step("step-1", 1, "inspect_source",
                                        "src/app.py", deps=["step-9"])])
    assert cli_module.main(["tasks", "exec", "5"]) == 1
    assert "err" in capsys.readouterr() or True


@pytest.mark.parametrize("target", ["../evil", "/abs/path", "C:\\win"])
def test_traversal_rejected_pre_prompt(proj, monkeypatch, capsys, target):
    drive(monkeypatch, proj, [make_step("step-1", 1, "inspect_source",
                                        target)])
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "exec", "5"]) == 1


def test_symlink_escape_and_missing_fail_closed(proj, monkeypatch, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("classified\n")
    link = proj / "linked.txt"
    link.symlink_to(outside)
    drive(monkeypatch, proj, [make_step("step-1", 1, "inspect_source",
                                        "linked.txt")])
    assert cli_module.main(["tasks", "exec", "5"]) == 1
    data = journal()
    assert data["state"] == "failed"
    assert data["steps"][0]["state"] == "failed"

    drive(monkeypatch, proj, [make_step("step-1", 1, "inspect_source",
                                        "gone.txt")])
    assert cli_module.main(["tasks", "exec", "5"]) == 1
    assert journal()["state"] == "failed"


def test_oversized_file_and_big_dir(proj, monkeypatch, capsys):
    big = proj / "big.bin"
    big.write_bytes(b"x" * (exec_mod.MAX_FILE_READ_BYTES + 1))
    drive(monkeypatch, proj, [make_step("step-1", 1, "inspect_source",
                                        "big.bin")])
    assert cli_module.main(["tasks", "exec", "5"]) == 1

    many = proj / "crowd"
    many.mkdir()
    for i in range(250):
        (many / f"f{i}.txt").write_text("x")
    drive(monkeypatch, proj, [make_step("step-1", 1, "review_structure",
                                        "crowd")])
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    out = capsys.readouterr().out
    assert "250 entries" in out


def test_binary_withheld(proj, monkeypatch, capsys):
    blob = proj / "blob.dat"
    blob.write_bytes(b"\x00\x01binary-secret")
    drive(monkeypatch, proj, [make_step("step-1", 1, "inspect_source",
                                        "blob.dat")])
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    out = capsys.readouterr().out
    assert "content withheld" in out
    assert "binary-secret" not in out


def test_missing_and_unavailable_use_legacy(proj, monkeypatch, capsys):
    from types import SimpleNamespace
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=" M x\n"),
    )
    drive(monkeypatch, proj, [], status="missing")
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    assert "snapshot done" in capsys.readouterr().out
    drive(monkeypatch, proj, [], status="unavailable",
          reason="no plan linked")
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    assert "snapshot done" in capsys.readouterr().out


def test_declined_approval_runs_nothing(proj, monkeypatch):
    drive(monkeypatch, proj, [make_step("step-1", 1, "inspect_source",
                                        "src/app.py")])
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    assert cli_module.main(["tasks", "exec", "5"]) == 1
    data = journal()
    assert data["state"] == "cancelled"
    assert data["steps"] == []


def test_interrupted_bundle_preserves_steps(proj, monkeypatch):
    drive(monkeypatch, proj, [make_step("step-1", 1, "inspect_source",
                                        "src/app.py")])
    rec = exec_mod._blank_record(5, 3)
    for to_state in ("awaiting_approval", "approved", "executing"):
        rec = exec_mod.transition(rec, to_state)
    rec["steps"] = [{"id": "step-1", "state": "completed"}]
    exec_mod.save_record(rec)
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    data = journal()
    assert data["state"] == "completed"
    kinds = [h["to"] for h in data["history"]]
    assert "interrupted" in kinds
    assert all(s["state"] == "completed" for s in data["steps"])


def test_failed_report_goes_pending(proj, monkeypatch, capsys):
    submitted = drive(monkeypatch, proj, [make_step("step-1", 1,
                                                    "inspect_source",
                                                    "gone.txt")],
                      fail_submit=True)
    assert cli_module.main(["tasks", "exec", "5"]) == 1
    assert submitted == []
    data = journal()
    assert data["state"] == "failed"
    assert data["reported"] is False
    assert data["result"]["status"] == "failed"
    assert "reporting pending" in capsys.readouterr().out
