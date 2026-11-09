"""Stage 3.6C execution-report submission tests (mocked HTTP)."""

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


def drive(monkeypatch, local, calls, fail_submit=False):
    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries/5") and method == "GET":
            return {
                "id": 5,
                "status": "claimed",
                "title": "Task",
                "description": "Do X.",
                "managed_project_id": 3,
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
                raise ApiError("cannot reach server.", status_code=None)
            body = kwargs.get("body") or {}
            calls.append(body)
            return {"id": 7, "delivery_id": 5, "duplicate": False}
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="ok"),
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": "APPROVE 5")


def journal():
    path = os.path.join(exec_mod.journal_dir(), "5.json")
    with open(path) as fh:
        return json.load(fh)


def test_exec_submits_and_marks_reported(proj, monkeypatch, capsys):
    calls = []
    drive(monkeypatch, proj, calls)
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    assert len(calls) == 1
    assert calls[0]["status"] == "completed"
    assert calls[0]["idempotency_key"]
    assert "SECRET" not in json.dumps(calls[0])
    assert "reported execution #7." in capsys.readouterr().out
    data = journal()
    assert data["reported"] is True
    assert data["report_id"] == 7
    assert data["result"]["status"] == "completed"


def test_offline_keeps_result_pending(proj, monkeypatch, capsys):
    calls = []
    drive(monkeypatch, proj, calls, fail_submit=True)
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    out = capsys.readouterr().out
    assert "snapshot done" in out
    assert "reporting pending" in out
    data = journal()
    assert data["state"] == "completed"
    assert data["reported"] is False
    assert data["result"]["status"] == "completed"


def test_report_retries_without_reexecution(proj, monkeypatch, capsys):
    calls = []
    drive(monkeypatch, proj, calls, fail_submit=True)
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    first_key = journal()["report_key"]
    runs = []
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: runs.append(1) or SimpleNamespace(
            returncode=0, stdout=""
        ),
    )

    submitted = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries/5/executions"):
            submitted.append((kwargs.get("body") or {}))
            return {"id": 7, "delivery_id": 5, "duplicate": False}
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["tasks", "report", "5"]) == 0
    assert runs == []
    assert len(submitted) == 1
    assert submitted[0]["idempotency_key"] == first_key
    assert submitted[0]["status"] == "completed"
    assert journal()["reported"] is True
    assert "reported execution #7." in capsys.readouterr().out


def test_report_already_reported_short_circuits(proj, monkeypatch, capsys):
    calls = []
    drive(monkeypatch, proj, calls)
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    assert cli_module.main(["tasks", "report", "5"]) == 0
    assert len(calls) == 1
    assert "already reported" in capsys.readouterr().out


def test_report_without_result_refused(proj, monkeypatch, capsys):
    from devactive import api as api_pkg  # noqa: F401
    monkeypatch.setattr(
        api_module, "_request", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("no HTTP expected")
        ),
    )
    assert cli_module.main(["tasks", "report", "5"]) == 1
    assert "no stored execution result" in capsys.readouterr().err


def test_submitted_output_is_redacted(proj, monkeypatch):
    calls = []
    drive(monkeypatch, proj, calls)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            returncode=0, stdout="token=TOPSECRET123\nok"
        ),
    )
    assert cli_module.main(["tasks", "exec", "5"]) == 0
    assert "TOPSECRET123" not in calls[0]["output_excerpt"]
