"""Stage 3.6K post-approval preflight tests (mocked HTTP, real temp files).

Each test mutates the world from inside the approval prompt — the
exact TOCTOU window — and requires the whole proposal to be refused
with nothing written, a failed journal outcome, and a failed report.
"""

import hashlib
import json
import os

from devactive import api as api_module
from devactive import cli as cli_module
from devactive import config as config_module
from devactive import execution as exec_mod


def sha(data):
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


def proj_factory(tmp_path, monkeypatch):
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


class Backend:
    """Stateful fake backend; flags take effect after the first round."""

    def __init__(self, local):
        self.local = local
        self.submitted = []
        self.delivery_calls = 0
        self.project_calls = 0
        self.delivery_status_late = "claimed"
        self.device_revoked_late = False
        self.projects_late = None

    def __call__(self, method, url, **kwargs):
        if url.endswith("/devices/me/deliveries/5") and method == "GET":
            self.delivery_calls += 1
            if self.device_revoked_late and self.delivery_calls > 1:
                raise api_module.ApiError("device is revoked.")
            status = (
                "claimed"
                if self.delivery_calls == 1
                else self.delivery_status_late
            )
            return {
                "id": 5,
                "status": status,
                "title": "Task",
                "description": "Do X.",
                "managed_project_id": 3,
                "experience_id": 42,
            }
        if url.endswith("/devices/me/projects"):
            self.project_calls += 1
            if self.project_calls > 1 and self.projects_late is not None:
                return self.projects_late
            return [
                {
                    "id": 3,
                    "status": "authorized",
                    "name": "app",
                    "local_path": str(self.local),
                }
            ]
        if url.endswith("/devices/me/deliveries/5/executions"):
            self.submitted.append(kwargs.get("body") or {})
            return {"id": 8, "delivery_id": 5, "duplicate": False}
        raise AssertionError(f"unexpected {method} {url}")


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


def snapshot(local):
    state = {}
    for path in sorted(local.rglob("*")):
        if path.is_symlink():
            state[str(path)] = ("link", os.readlink(path))
        elif path.is_file():
            state[str(path)] = ("file", path.read_bytes())
        else:
            state[str(path)] = ("dir", None)
    return state


def drive(monkeypatch, backend):
    monkeypatch.setattr(api_module, "_request", backend)


def confirmed_digest():
    return exec_mod.proposal_digest(journal()["proposal"]["files"])


def check_refused(submitted, capsys, why):
    assert why in capsys.readouterr().err
    data = journal()
    assert data["apply"]["state"] == "failed"
    assert "post-approval revalidation failed" in data["apply"]["reason"]
    assert "nothing was written" in data["apply"]["reason"]
    assert submitted and submitted[0]["status"] == "failed"
    assert submitted[0]["changed_files"] == []


def test_content_changed_during_approval(tmp_path, monkeypatch, capsys):
    local = proj_factory(tmp_path, monkeypatch)
    backend = Backend(local)
    drive(monkeypatch, backend)
    seed([make_entry(local, "src/keep.py", "write", "kept(v2)\n")])
    digest = confirmed_digest()

    def fake_input(prompt=""):
        (local / "src" / "keep.py").write_text("tampered()\n")
        return f"APPLY 5 {digest}"

    monkeypatch.setattr("builtins.input", fake_input)
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    # The prompt-time tamper stands, but the apply must not have
    # overwritten it with the proposed content.
    assert (local / "src" / "keep.py").read_text() == "tampered()\n"
    check_refused(
        backend.submitted, capsys, "changed since the proposal",
    )


def test_symlink_swapped_in_during_approval(
    tmp_path, monkeypatch, capsys
):
    local = proj_factory(tmp_path, monkeypatch)
    backend = Backend(local)
    drive(monkeypatch, backend)
    seed([make_entry(local, "src/old.py", "delete")])
    digest = confirmed_digest()
    victim = tmp_path / "victim.txt"
    victim.write_text("victim\n")

    answers = iter([f"APPLY 5 {digest}", "DELETE 5 src/old.py"])

    def fake_input(prompt=""):
        if "APPLY" in prompt:
            target = local / "src" / "old.py"
            target.unlink()
            target.symlink_to(victim)
        return next(answers)

    monkeypatch.setattr("builtins.input", fake_input)
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    # The swapped-in link and its outside target are both untouched:
    # the link was not unlinked and the target was not deleted.
    assert (local / "src" / "old.py").is_symlink()
    assert victim.read_text() == "victim\n"
    check_refused(backend.submitted, capsys, "post-approval revalidation")
    reason = journal()["apply"]["reason"]
    assert "symlink" in reason or "escapes the project root" in reason


def test_creation_target_appears_during_approval(
    tmp_path, monkeypatch, capsys
):
    local = proj_factory(tmp_path, monkeypatch)
    backend = Backend(local)
    drive(monkeypatch, backend)
    seed([make_entry(local, "src/new.py", "create", "new\n")])
    digest = confirmed_digest()

    def fake_input(prompt=""):
        (local / "src" / "new.py").write_text("squatter\n")
        return f"APPLY 5 {digest}"

    monkeypatch.setattr("builtins.input", fake_input)
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    # The squatter file stands; the apply must not have overwritten it.
    assert (local / "src" / "new.py").read_text() == "squatter\n"
    check_refused(backend.submitted, capsys, "already exists")


def test_delivery_cancelled_during_approval(
    tmp_path, monkeypatch, capsys
):
    local = proj_factory(tmp_path, monkeypatch)
    backend = Backend(local)
    backend.delivery_status_late = "cancelled"
    drive(monkeypatch, backend)
    seed([make_entry(local, "src/keep.py", "write", "kept(v2)\n")])
    digest = confirmed_digest()
    before = snapshot(local)
    monkeypatch.setattr(
        "builtins.input", lambda prompt="": f"APPLY 5 {digest}"
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert snapshot(local) == before
    check_refused(backend.submitted, capsys, "is now cancelled")


def test_device_revoked_during_approval(tmp_path, monkeypatch, capsys):
    local = proj_factory(tmp_path, monkeypatch)
    backend = Backend(local)
    backend.device_revoked_late = True
    drive(monkeypatch, backend)
    seed([make_entry(local, "src/keep.py", "write", "kept(v2)\n")])
    digest = confirmed_digest()
    before = snapshot(local)
    monkeypatch.setattr(
        "builtins.input", lambda prompt="": f"APPLY 5 {digest}"
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert snapshot(local) == before
    check_refused(backend.submitted, capsys, "revoked")


def test_project_deauthorized_during_approval(
    tmp_path, monkeypatch, capsys
):
    local = proj_factory(tmp_path, monkeypatch)
    backend = Backend(local)
    backend.projects_late = []
    drive(monkeypatch, backend)
    seed([make_entry(local, "src/keep.py", "write", "kept(v2)\n")])
    digest = confirmed_digest()
    before = snapshot(local)
    monkeypatch.setattr(
        "builtins.input", lambda prompt="": f"APPLY 5 {digest}"
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert snapshot(local) == before
    check_refused(backend.submitted, capsys, "not registered")


def test_proposal_tampered_during_approval(
    tmp_path, monkeypatch, capsys
):
    local = proj_factory(tmp_path, monkeypatch)
    backend = Backend(local)
    drive(monkeypatch, backend)
    seed(
        [
            make_entry(local, "src/keep.py", "write", "kept(v2)\n"),
            make_entry(local, "src/old.py", "delete"),
        ]
    )
    digest = confirmed_digest()

    def fake_input(prompt=""):
        if "APPLY" in prompt:
            data = journal()
            for entry in data["proposal"]["files"]:
                if entry["path"] == "src/old.py":
                    entry["op"] = "write"
                    entry["proposed_content"] = "resurrected()\n"
                    entry["proposed_sha256"] = sha("resurrected()\n")
            with open(
                os.path.join(exec_mod.journal_dir(), "5.json"), "w"
            ) as fh:
                json.dump(data, fh)
            return f"APPLY 5 {digest}"
        return "DELETE 5 src/old.py"

    before = snapshot(local)
    monkeypatch.setattr("builtins.input", fake_input)
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    # The journal tampering must not have changed any project file.
    assert snapshot(local) == before
    check_refused(
        backend.submitted, capsys, "changed after approval",
    )


def test_preflight_passes_when_nothing_changes(
    tmp_path, monkeypatch, capsys
):
    local = proj_factory(tmp_path, monkeypatch)
    backend = Backend(local)
    drive(monkeypatch, backend)
    seed(
        [
            make_entry(local, "src/keep.py", "write", "kept(v2)\n"),
            make_entry(local, "src/old.py", "delete"),
        ]
    )
    digest = confirmed_digest()
    answers = iter([f"APPLY 5 {digest}", "DELETE 5 src/old.py"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    assert (local / "src" / "keep.py").read_text() == "kept(v2)\n"
    assert not (local / "src" / "old.py").exists()
    assert journal()["apply"]["state"] == "applied"
    assert backend.submitted[0]["status"] == "completed"
