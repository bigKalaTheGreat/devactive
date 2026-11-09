"""Stage 3.6H delete/replace tests (mocked HTTP, real temp files)."""

import hashlib
import json
import os
import stat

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
    (local / "src" / "old.py").write_text("obsolete()\n")
    (local / "src" / "keep.py").write_text("keep()\n")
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
    import subprocess

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("no subprocess expected")
        ),
    )
    return local


def sha(data):
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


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


def make_entry(local, rel, op, proposed_text=""):
    target = local / rel
    if target.exists() and not target.is_symlink():
        original = target.read_bytes()
    else:
        original = b""
    return {
        "path": rel,
        "op": op,
        "create": op == "create",
        "original_sha256": sha(original),
        "proposed_sha256": sha(proposed_text.encode()),
        "original_content": original.decode("utf-8", errors="replace"),
        "proposed_content": proposed_text,
    }


def seed(entries):
    record = exec_mod._blank_record(5, 3)
    record["proposal"] = {
        "summary": "s",
        "files": entries,
        "accepted": True,
    }
    exec_mod.save_record(record)
    return entries


def journal():
    with open(os.path.join(exec_mod.journal_dir(), "5.json")) as fh:
        return json.load(fh)


def test_delete_success_with_quarantine(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    seed([make_entry(proj, "src/old.py", "delete")])
    digest = exec_mod.proposal_digest(journal()["proposal"]["files"])
    answers = iter([f"APPLY 5 {digest}", "DELETE 5 src/old.py"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    out = capsys.readouterr().out
    assert "deleted files:" in out
    assert not (proj / "src" / "old.py").exists()
    data = journal()
    assert data["apply"]["state"] == "applied"
    backups = data["apply"]["backups"]
    assert "src/old.py" in backups
    with open(backups["src/old.py"], "rb") as fh:
        assert fh.read() == b"obsolete()\n"
    assert stat.S_IMODE(os.stat(backups["src/old.py"]).st_mode) == 0o600
    assert submitted and submitted[0]["status"] == "completed"
    assert submitted[0]["changed_files"] == ["src/old.py"]
    assert "deleted: src/old.py" in submitted[0]["output_excerpt"]


def test_replace_success_preserves_mode(proj, monkeypatch):
    submitted = []
    drive(monkeypatch, proj, submitted)
    os.chmod(proj / "src" / "keep.py", 0o640)
    seed([make_entry(proj, "src/keep.py", "replace", "kept(v2)\n")])
    digest = exec_mod.proposal_digest(journal()["proposal"]["files"])
    answers = iter([f"APPLY 5 {digest}", "REPLACE 5 src/keep.py"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    assert (proj / "src" / "keep.py").read_text() == "kept(v2)\n"
    assert stat.S_IMODE(os.stat(proj / "src" / "keep.py").st_mode) == 0o640
    assert journal()["apply"]["state"] == "applied"
    assert "replaced: src/keep.py" in submitted[0]["output_excerpt"]


def test_per_file_approval_required(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    digest_entries = [
        make_entry(proj, "src/old.py", "delete"),
        make_entry(proj, "src/keep.py", "write", "kept(v2)\n"),
    ]
    seed(digest_entries)
    digest = exec_mod.proposal_digest(digest_entries)
    answers = iter([f"APPLY 5 {digest}", "no"])

    monkeypatch.setattr(
        "builtins.input", lambda prompt="": next(answers)
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    # Declining one destructive file aborts everything: no writes at all.
    assert (proj / "src" / "old.py").read_text() == "obsolete()\n"
    assert (proj / "src" / "keep.py").read_text() == "keep()\n"
    assert journal().get("apply") is None
    assert submitted == []


def test_creation_does_not_imply_deletion(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    create = {
        "path": "src/new.py",
        "op": "create",
        "create": True,
        "original_sha256": sha(b""),
        "proposed_sha256": sha("new\n"),
        "original_content": "",
        "proposed_content": "new\n",
    }
    seed([create, make_entry(proj, "src/old.py", "delete")])

    def seed_entries():
        return journal()["proposal"]["files"]

    answers = iter(
        [
            f"APPLY 5 {exec_mod.proposal_digest(seed_entries())}",
            "no",
        ]
    )

    monkeypatch.setattr(
        "builtins.input", lambda prompt="": next(answers)
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert not (proj / "src" / "new.py").exists()
    assert (proj / "src" / "old.py").read_text() == "obsolete()\n"


def test_delete_hash_mismatch_and_symlink_refused(proj, monkeypatch, capsys, tmp_path):
    submitted = []
    drive(monkeypatch, proj, submitted)
    seed([make_entry(proj, "src/old.py", "delete")])
    (proj / "src" / "old.py").write_text("changed\n")
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "changed since the proposal" in capsys.readouterr().err
    outside = tmp_path / "victim.txt"
    outside.write_text("victim\n")
    link = proj / "src" / "link.py"
    link.symlink_to(outside)
    bad = make_entry(proj, "src/old.py", "delete")
    (proj / "src" / "old.py").write_text("obsolete()\n")
    bad["path"] = "src/link.py"
    bad["original_sha256"] = sha("victim\n")
    bad["original_content"] = "victim\n"
    seed([bad])
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    err = capsys.readouterr().err
    assert "escapes the project root" in err or "symlink" in err
    assert outside.read_text() == "victim\n"
    assert link.is_symlink()
    # A symlink pointing inside the root is still refused as a symlink.
    inner = proj / "src" / "real.py"
    inner.write_text("real\n")
    inlink = proj / "src" / "inlink.py"
    inlink.symlink_to(inner)
    bad2 = make_entry(proj, "src/old.py", "delete")
    bad2["path"] = "src/inlink.py"
    bad2["original_sha256"] = sha("real\n")
    bad2["original_content"] = "real\n"
    seed([bad2])
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "symlink" in capsys.readouterr().err
    assert inner.read_text() == "real\n"


def test_delete_traversal_refused(proj, monkeypatch, capsys, tmp_path):
    submitted = []
    drive(monkeypatch, proj, submitted)
    seed(
        [
            {
                "path": "../evil.py",
                "op": "delete",
                "original_sha256": sha("x\n"),
                "proposed_sha256": sha(""),
                "original_content": "x\n",
                "proposed_content": "",
            }
        ]
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert not (tmp_path / "evil.py").exists()


def test_partial_failure_restores_deleted(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    seed(
        [
            make_entry(proj, "src/old.py", "delete"),
            make_entry(proj, "src/keep.py", "write", "kept(v2)\n"),
        ]
    )
    real_write = exec_mod.write_file_confined

    def flaky(target, data, mode):
        if target.endswith("keep.py"):
            raise OSError("disk full")
        return real_write(target, data, mode)

    monkeypatch.setattr(exec_mod, "write_file_confined", flaky)
    digest = exec_mod.proposal_digest(journal()["proposal"]["files"])
    answers = iter([f"APPLY 5 {digest}", "DELETE 5 src/old.py"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert (proj / "src" / "old.py").read_text() == "obsolete()\n"
    assert (proj / "src" / "keep.py").read_text() == "keep()\n"
    data = journal()
    assert data["apply"]["state"] == "rolled-back"
    assert "src/old.py" in data["apply"]["reason"]
    assert submitted and submitted[0]["status"] == "failed"


def test_interrupted_delete_recovery(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    entry = make_entry(proj, "src/old.py", "delete")
    # Dead run completed the deletion.
    (proj / "src" / "old.py").unlink()
    seed(
        [entry],
        # apply state set below via journal edit
    )
    data = journal()
    data["apply"] = {"state": "applying", "files": ["src/old.py"]}
    exec_mod.save_record(data)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    assert "already completed" in capsys.readouterr().out
    assert journal()["apply"]["state"] == "applied"
    # Clean retry: file still original, proceeds to approval.
    (proj / "src" / "old.py").write_text("obsolete()\n")
    seed([entry])
    data = journal()
    data["apply"] = {"state": "applying", "files": ["src/old.py"]}
    exec_mod.save_record(data)
    digest = exec_mod.proposal_digest(journal()["proposal"]["files"])
    answers = iter([f"APPLY 5 {digest}", "DELETE 5 src/old.py"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    assert not (proj / "src" / "old.py").exists()
    # Mixed state: content changed externally, refuse.
    (proj / "src" / "old.py").write_text("someone else\n")
    seed([entry])
    data = journal()
    data["apply"] = {"state": "applying", "files": ["src/old.py"]}
    exec_mod.save_record(data)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "manual inspection" in capsys.readouterr().err
    assert (proj / "src" / "old.py").read_text() == "someone else\n"


def test_unknown_op_refused(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    entry = make_entry(proj, "src/old.py", "delete")
    entry["op"] = "rename"
    seed([entry])
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "unknown operation" in capsys.readouterr().err
