"""Stage 3.6H-2 new-file creation tests (mocked HTTP, real temp files)."""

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
    (local / "src" / "keep.py").write_text("keep\n")
    (local / "src" / "sub").mkdir()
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


EMPTY_SHA = sha("")


def drive(monkeypatch, local, submitted):
    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries/5") and method == "GET":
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
                    "local_path": str(local),
                }
            ]
        if url.endswith("/devices/me/deliveries/5/executions"):
            submitted.append(kwargs.get("body") or {})
            return {"id": 8, "delivery_id": 5, "duplicate": False}
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)


def seed(entries, apply_state=None):
    record = exec_mod._blank_record(5, 3)
    record["proposal"] = {
        "summary": "s",
        "files": entries,
        "accepted": True,
    }
    if apply_state is not None:
        record["apply"] = apply_state
    exec_mod.save_record(record)


def create_entry(rel, proposed):
    return {
        "path": rel,
        "create": True,
        "original_sha256": EMPTY_SHA,
        "proposed_sha256": sha(proposed),
        "original_content": "",
        "proposed_content": proposed,
    }


def modify_entry(local, rel, proposed):
    original = (local / rel).read_text()
    return {
        "path": rel,
        "create": False,
        "original_sha256": sha(original),
        "proposed_sha256": sha(proposed),
        "original_content": original,
        "proposed_content": proposed,
    }


def journal():
    with open(os.path.join(exec_mod.journal_dir(), "5.json")) as fh:
        return json.load(fh)


def approve_input():
    return "APPLY 5 " + exec_mod.proposal_digest(
        journal()["proposal"]["files"]
    )


def test_create_and_modify_end_to_end(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    entries = [
        create_entry("src/new.py", "new file\n"),
        create_entry("src/sub/deep.py", "deep\n"),
        modify_entry(proj, "src/keep.py", "kept!\n"),
    ]
    seed(entries)
    monkeypatch.setattr(
        "builtins.input", lambda prompt="": approve_input()
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    out = capsys.readouterr().out
    assert "new files (will be created):" in out
    assert "modified files:" in out
    assert (proj / "src" / "new.py").read_text() == "new file\n"
    assert stat.S_IMODE(os.stat(proj / "src" / "new.py").st_mode) == 0o644
    assert (proj / "src" / "sub" / "deep.py").read_text() == "deep\n"
    assert (proj / "src" / "keep.py").read_text() == "kept!\n"
    data = journal()
    assert data["apply"]["state"] == "applied"
    assert submitted and submitted[0]["status"] == "completed"
    assert sorted(submitted[0]["changed_files"]) == [
        "src/keep.py",
        "src/new.py",
        "src/sub/deep.py",
    ]


def test_existing_target_and_missing_parent_refused(
    proj, monkeypatch, capsys
):
    submitted = []
    drive(monkeypatch, proj, submitted)
    seed([create_entry("src/keep.py", "x\n")])
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "already exists" in capsys.readouterr().err
    seed([create_entry("src/nodir/f.py", "x\n")])
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "does not exist" in capsys.readouterr().err
    assert not (proj / "src" / "nodir").exists()
    assert submitted[0]["status"] == "failed"


def test_traversal_and_symlink_parent_refused(
    proj, monkeypatch, capsys, tmp_path
):
    submitted = []
    drive(monkeypatch, proj, submitted)
    seed([create_entry("../evil.py", "x\n")])
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert not (tmp_path / "evil.py").exists()
    outside = tmp_path / "ext"
    outside.mkdir()
    (proj / "src" / "linkdir").symlink_to(outside, target_is_directory=True)
    seed([create_entry("src/linkdir/f.py", "x\n")])
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert list(outside.iterdir()) == []


def test_hash_binding_enforced(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    bad = create_entry("src/new.py", "new file\n")
    bad["proposed_content"] = "tampered\n"
    seed([bad])
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "does not match its hash" in capsys.readouterr().err
    assert not (proj / "src" / "new.py").exists()


def test_partial_failure_removes_only_created(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    entries = [
        modify_entry(proj, "src/keep.py", "kept!\n"),
        create_entry("src/a.py", "a\n"),
        create_entry("src/b.py", "b\n"),
    ]
    seed(entries)
    real_create = exec_mod.create_file_confined

    def flaky(target, data, mode):
        if target.endswith("b.py"):
            raise OSError("disk full")
        return real_create(target, data, mode)

    monkeypatch.setattr(exec_mod, "create_file_confined", flaky)
    monkeypatch.setattr("builtins.input", lambda prompt="": approve_input())
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert (proj / "src" / "keep.py").read_text() == "keep\n"
    assert not (proj / "src" / "a.py").exists()
    assert not (proj / "src" / "b.py").exists()
    data = journal()
    assert data["apply"]["state"] == "rolled-back"
    assert submitted and submitted[0]["status"] == "failed"


def test_interrupted_create_recovery(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    entries = [create_entry("src/new.py", "new file\n")]
    # Fully written by the dead run: reconcile without rewriting.
    (proj / "src" / "new.py").write_text("new file\n")
    seed(
        entries,
        apply_state={"state": "applying", "files": ["src/new.py"]},
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    assert "already completed" in capsys.readouterr().out
    # Absent file: clean retry proceeds to approval.
    (proj / "src" / "new.py").unlink()
    seed(
        entries,
        apply_state={"state": "applying", "files": ["src/new.py"]},
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": approve_input())
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    assert (proj / "src" / "new.py").read_text() == "new file\n"
    # Foreign content: refuse, never remove.
    (proj / "src" / "new.py").write_text("someone else\n")
    seed(
        entries,
        apply_state={"state": "applying", "files": ["src/new.py"]},
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "manual inspection" in capsys.readouterr().err
    assert (proj / "src" / "new.py").read_text() == "someone else\n"


def test_duplicate_create_refused(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    seed(
        [create_entry("src/new.py", "new file\n")],
        apply_state={"state": "applied", "files": ["src/new.py"]},
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "already applied" in capsys.readouterr().err
    assert submitted == []
