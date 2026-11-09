"""Stage 3.6G proposal command tests (mocked HTTP)."""

import json
import os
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
    (local / "src" / "app.py").write_text("print('hello')\n")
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


def envelope(*, experience_id=42, steps=None):
    if steps is None:
        steps = [
            {
                "id": "step-1",
                "order": 1,
                "kind": "inspect_source",
                "path": "src/app.py",
                "detail": "look",
                "expected_outcome": "report",
                "depends_on": [],
            }
        ]
    return {
        "status": "ready",
        "bundle": {
            "schema_version": "1",
            "experience_id": experience_id,
            "objective": "Fix it",
            "steps": steps,
            "requirements": [],
        },
    }


def drive(monkeypatch, local, env, proposal=None, inputs=None):
    calls = []
    answers = iter(inputs or ["PROPOSE 5", "ACCEPT 5"])
    diff_entry = {
        "path": "src/app.py",
        "original_sha256": "a" * 64,
        "proposed_sha256": "b" * 64,
        "proposed_content": "print('hi')\n",
        "diff": "--- a/src/app.py\n+++ b/src/app.py\n-print('hello')\n+print('hi')",
        "truncated": False,
    }

    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries/5") and method == "GET":
            return {
                "id": 5,
                "status": "claimed",
                "title": "Task",
                "description": "Do X.",
                "managed_project_id": 3,
                "experience_id": 42,
                "instructions": env,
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
        if url.endswith("/devices/me/deliveries/5/proposal"):
            body = kwargs.get("body") or {}
            calls.append(body)
            if proposal == "error":
                from devactive.api import ApiError

                raise ApiError("down", status_code=None)
            return {
                "delivery_id": 5,
                "summary": "Greet",
                "files": [diff_entry],
            }
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    monkeypatch.setattr(
        "builtins.input", lambda prompt="": next(answers)
    )
    return calls


def journal():
    with open(os.path.join(exec_mod.journal_dir(), "5.json")) as fh:
        return json.load(fh)


def test_accept_flow_journals_hashes(proj, monkeypatch, capsys):
    before = (proj / "src" / "app.py").read_bytes()
    calls = drive(monkeypatch, proj, envelope())
    assert cli_module.main(["tasks", "propose", "5"]) == 0
    out = capsys.readouterr().out
    assert "print('hi')" in out
    assert "--- proposed src/app.py ---" in out
    assert "no files were modified" in out
    assert len(calls) == 1
    sent = calls[0]["files"][0]
    assert sent["path"] == "src/app.py"
    assert "print('hello')" in sent["content"]
    assert (proj / "src" / "app.py").read_bytes() == before
    data = journal()
    assert data["proposal"]["accepted"] is True
    assert data["proposal"]["files"][0]["original_sha256"] == "a" * 64
    assert data["proposal"]["files"][0]["path"] == "src/app.py"


def test_decline_modifies_nothing(proj, monkeypatch):
    before = (proj / "src" / "app.py").read_bytes()
    drive(monkeypatch, proj, envelope(), inputs=["PROPOSE 5", "no"])
    assert cli_module.main(["tasks", "propose", "5"]) == 0
    assert journal()["proposal"]["accepted"] is False
    assert (proj / "src" / "app.py").read_bytes() == before


def test_wrong_experience_refused(proj, monkeypatch, capsys):
    drive(monkeypatch, proj, envelope(experience_id=99),
          inputs=["PROPOSE 5"])
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "propose", "5"]) == 1
    assert "another task" in capsys.readouterr().err


def test_oversized_local_file_refused(proj, monkeypatch, capsys):
    big = proj / "src" / "big.py"
    big.write_bytes(b"x" * 10_001)
    steps = [
        {
            "id": "step-1",
            "order": 1,
            "kind": "inspect_source",
            "path": "src/big.py",
            "detail": "look",
            "expected_outcome": "report",
            "depends_on": [],
        }
    ]
    calls = drive(monkeypatch, proj, envelope(steps=steps))
    assert cli_module.main(["tasks", "propose", "5"]) == 1
    assert calls == []
    assert "no readable files" in capsys.readouterr().err


def test_declined_request_sends_nothing(proj, monkeypatch):
    calls = drive(monkeypatch, proj, envelope(), inputs=["no"])
    assert cli_module.main(["tasks", "propose", "5"]) == 1
    assert calls == []


def test_no_bundle_refused(proj, monkeypatch, capsys):
    drive(monkeypatch, proj, {"status": "unavailable", "reason": "x"})
    assert cli_module.main(["tasks", "propose", "5"]) == 1
    assert "No executable instruction bundle" in capsys.readouterr().err
