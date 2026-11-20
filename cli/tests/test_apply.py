"""Stage 3.6H apply tests (mocked HTTP, real temp files)."""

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


def drive(monkeypatch, local, submitted, fail_report=False, status="claimed"):
    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries/5") and method == "GET":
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
        if url.endswith("/devices/me/deliveries/5/executions"):
            if fail_report:
                from devactive.api import ApiError

                raise ApiError("down", status_code=None)
            body = kwargs.get("body") or {}
            submitted.append(body)
            return {"id": 8, "delivery_id": 5, "duplicate": False}
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)


def seed_record(entries, accepted=True, apply_state=None, project_id=3):
    record = exec_mod._blank_record(5, project_id)
    record["proposal"] = {
        "summary": "s",
        "files": entries,
        "accepted": accepted,
    }
    if apply_state is not None:
        record["apply"] = apply_state
    exec_mod.save_record(record)
    return record


def entry(local, rel, proposed_text):
    target = local / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    original = f"orig-{rel}\n"
    target.write_text(original)
    os.chmod(target, 0o640)
    return {
        "path": rel,
        "original_sha256": sha(original),
        "proposed_sha256": sha(proposed_text),
        "original_content": original,
        "proposed_content": proposed_text,
    }


def journal():
    with open(os.path.join(exec_mod.journal_dir(), "5.json")) as fh:
        return json.load(fh)


def test_successful_apply(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    e = entry(proj, "src/app.py", "new-app\n")
    seed_record([e])
    monkeypatch.setattr("builtins.input", lambda prompt="": "APPLY 5 " + exec_mod.proposal_digest(journal()["proposal"]["files"]))
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    out = capsys.readouterr().out
    assert "applied 1 file(s)" in out
    assert "no commit" in out
    assert (proj / "src" / "app.py").read_text() == "new-app\n"
    assert stat.S_IMODE(os.stat(proj / "src" / "app.py").st_mode) == 0o640
    data = journal()
    assert data["apply"]["state"] == "applied"
    assert submitted and submitted[0]["status"] == "completed"
    assert submitted[0]["changed_files"] == ["src/app.py"]


def test_hash_mismatch_rejects_all(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    e1 = entry(proj, "src/a.py", "new-a\n")
    e2 = entry(proj, "src/b.py", "new-b\n")
    seed_record([e1, e2])
    (proj / "src" / "b.py").write_text("tampered\n")
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "changed since the proposal" in capsys.readouterr().err
    assert (proj / "src" / "a.py").read_text() == "orig-src/a.py\n"
    assert (proj / "src" / "b.py").read_text() == "tampered\n"
    assert journal()["apply"]["state"] == "failed"
    assert submitted and submitted[0]["status"] == "failed"


def test_wrong_delivery_and_missing_approval(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    e = entry(proj, "src/app.py", "new-app\n")
    seed_record([e])
    assert cli_module.main(["tasks", "apply", "6"]) == 1
    assert "no accepted proposal" in capsys.readouterr().err
    assert submitted == []
    other = proj / "other.txt"
    other.write_text("x")
    assert cli_module.main(["tasks", "apply", "99"]) == 1


def test_declined_proposal_refused(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    e = entry(proj, "src/app.py", "new-app\n")
    seed_record([e], accepted=False)
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert submitted == []
    assert (proj / "src" / "app.py").read_text() == "orig-src/app.py\n"


def test_symlink_escape_refused(proj, monkeypatch, capsys, tmp_path):
    submitted = []
    drive(monkeypatch, proj, submitted)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside\n")
    link = proj / "src" / "link.py"
    link.symlink_to(outside)
    e = entry(proj, "src/real.py", "new\n")
    e["path"] = "src/link.py"
    e["original_sha256"] = sha("outside\n")
    e["original_content"] = "outside\n"
    seed_record([e])
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert outside.read_text() == "outside\n"
    assert journal()["apply"]["state"] == "failed"
    assert submitted and submitted[0]["status"] == "failed"


def test_partial_write_failure_rolls_back(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    e1 = entry(proj, "src/a.py", "new-a\n")
    e2 = entry(proj, "src/b.py", "new-b\n")
    seed_record([e1, e2])
    real_write = exec_mod.write_file_confined

    def flaky(target, data, mode):
        if target.endswith("b.py") and data == b"new-b\n":
            raise OSError("disk full")
        return real_write(target, data, mode)

    monkeypatch.setattr(exec_mod, "write_file_confined", flaky)
    monkeypatch.setattr("builtins.input", lambda prompt="": "APPLY 5 " + exec_mod.proposal_digest(journal()["proposal"]["files"]))
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "rolled back" in capsys.readouterr().err
    assert (proj / "src" / "a.py").read_text() == "orig-src/a.py\n"
    assert (proj / "src" / "b.py").read_text() == "orig-src/b.py\n"
    data = journal()
    assert data["apply"]["state"] == "rolled-back"
    assert submitted and submitted[0]["status"] == "failed"


def test_interrupted_apply_recovery(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    e = entry(proj, "src/app.py", "new-app\n")
    # Already fully written by the dead run: reconcile, no rewrite.
    (proj / "src" / "app.py").write_text("new-app\n")
    seed_record(
        [e],
        apply_state={"state": "applying", "files": ["src/app.py"]},
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    assert "already completed" in capsys.readouterr().out
    assert journal()["apply"]["state"] == "applied"
    # Clean interrupted run: re-verified, then approval proceeds.
    (proj / "src" / "app.py").write_text("orig-src/app.py\n")
    seed_record(
        [e],
        apply_state={"state": "applying", "files": ["src/app.py"]},
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": "APPLY 5 " + exec_mod.proposal_digest(journal()["proposal"]["files"]))
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    assert (proj / "src" / "app.py").read_text() == "new-app\n"
    # Mixed state: refuse without touching anything.
    (proj / "src" / "app.py").write_text("weird\n")
    seed_record(
        [e],
        apply_state={"state": "applying", "files": ["src/app.py"]},
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "manual inspection" in capsys.readouterr().err
    assert (proj / "src" / "app.py").read_text() == "weird\n"


def test_duplicate_and_legacy_refused(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted)
    e = entry(proj, "src/app.py", "new-app\n")
    seed_record(
        [e], apply_state={"state": "applied", "files": ["src/app.py"]}
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "already applied" in capsys.readouterr().err
    assert submitted == []
    # Legacy proposal without appliable content.
    seed_record(
        [
            {
                "path": "src/app.py",
                "original_sha256": "a" * 64,
                "proposed_sha256": "b" * 64,
            }
        ]
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "fresh proposal" in capsys.readouterr().err
    # Traversal smuggled into the journal.
    bad = dict(e)
    bad["path"] = "../evil.py"
    seed_record([bad])
    assert cli_module.main(["tasks", "apply", "5"]) == 1


def test_report_pending_keeps_result(proj, monkeypatch, capsys):
    submitted = []
    drive(monkeypatch, proj, submitted, fail_report=True)
    e = entry(proj, "src/app.py", "new-app\n")
    seed_record([e])
    monkeypatch.setattr("builtins.input", lambda prompt="": "APPLY 5 " + exec_mod.proposal_digest(journal()["proposal"]["files"]))
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    assert "reporting pending" in capsys.readouterr().out
    assert submitted == []
    assert journal()["apply"]["state"] == "applied"
    assert journal()["reported"] is False


# -------------------------------------------------------------------
# Repair proposal compatibility tests (Stage 7C.3)
# -------------------------------------------------------------------


def _rp_entry_for_replace(local, rel, original_text, proposed_text,
                          plan_id="plan-abc", step_order=1,
                          step_fingerprint="fp-abc",
                          evidence_ids=None, root_cause="Root cause.",
                          modification_type="replace"):
    """Build a CLI proposal entry in the repair_plan_to_proposal format."""
    target = local / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(original_text)
    os.chmod(target, 0o640)
    return {
        "path": rel,
        "op": modification_type,
        "create": False,
        "original_sha256": sha(original_text),
        "proposed_sha256": sha(proposed_text),
        "original_content": original_text,
        "proposed_content": proposed_text,
        # Integrity binding from repair_plan_to_proposal
        "plan_id": plan_id,
        "step_fingerprint": step_fingerprint,
        "step_order": step_order,
        "evidence": evidence_ids or ["ev-1"],
        "root_cause": root_cause,
        "modification_type": modification_type,
    }


def _rp_entry_for_create(local, rel, proposed_text,
                         plan_id="plan-abc", step_order=1,
                         step_fingerprint="fp-abc",
                         evidence_ids=None, root_cause="Root cause."):
    """Build a CLI proposal entry for a new file (create op)."""
    target = local / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    return {
        "path": rel,
        "op": "create",
        "create": True,
        "original_sha256": sha(""),
        "proposed_sha256": sha(proposed_text),
        "original_content": "",
        "proposed_content": proposed_text,
        "plan_id": plan_id,
        "step_fingerprint": step_fingerprint,
        "step_order": step_order,
        "evidence": evidence_ids or ["ev-1"],
        "root_cause": root_cause,
        "modification_type": "write",
    }


def test_repair_proposal_successful_apply(proj, monkeypatch, capsys):
    """A repair-plan proposal is applied via the existing supervised
    apply flow."""
    submitted = []
    drive(monkeypatch, proj, submitted)
    e = _rp_entry_for_replace(proj, "src/app.py", "orig-app\n", "new-app\n")
    seed_record([e], accepted=True)
    digest = exec_mod.proposal_digest(
        journal()["proposal"]["files"]
    )
    responses = iter([
        f"APPLY 5 {digest}",      # main confirmation
        "REPLACE 5 src/app.py",   # operation-specific confirmation
    ])
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": next(responses),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    out = capsys.readouterr().out
    assert "applied 1 file(s)" in out
    assert (proj / "src" / "app.py").read_text() == "new-app\n"
    data = journal()
    assert data["apply"]["state"] == "applied"
    assert submitted and submitted[0]["status"] == "completed"


def test_repair_proposal_unapproved_rejected(proj, monkeypatch, capsys):
    """A proposal that is not accepted is refused."""
    submitted = []
    drive(monkeypatch, proj, submitted)
    e = _rp_entry_for_replace(proj, "src/app.py", "orig-app\n", "new-app\n")
    seed_record([e], accepted=False)
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "no accepted proposal" in capsys.readouterr().err
    assert submitted == []
    assert (proj / "src" / "app.py").read_text() == "orig-app.py\n"


def test_repair_proposal_altered_content_rejected(proj, monkeypatch, capsys):
    """Proposal content altered after creation is rejected."""
    submitted = []
    drive(monkeypatch, proj, submitted)
    e = _rp_entry_for_replace(proj, "src/app.py", "orig-app\n", "new-app\n")
    # Tamper with proposed content (hash no longer matches)
    e["proposed_content"] = "tampered\n"
    seed_record([e], accepted=True)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "stored proposed content does not match its hash" in \
        capsys.readouterr().err
    assert submitted == []
    assert (proj / "src" / "app.py").read_text() == "orig-app.py\n"


def test_repair_proposal_stale_source_rejected(proj, monkeypatch, capsys):
    """A source file changed after the proposal is rejected."""
    submitted = []
    drive(monkeypatch, proj, submitted)
    e = _rp_entry_for_replace(proj, "src/app.py", "orig-app\n", "new-app\n")
    # Tamper with the file on disk after proposal
    (proj / "src" / "app.py").write_text("stale-app\n")
    seed_record([e], accepted=True)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "changed since the proposal" in capsys.readouterr().err
    assert submitted == []
    assert (proj / "src" / "app.py").read_text() == "stale-app\n"


def test_repair_proposal_new_file_collision_rejected(
    proj, monkeypatch, capsys
):
    """A create proposal for an existing file is rejected."""
    submitted = []
    drive(monkeypatch, proj, submitted)
    # File already exists
    (proj / "src").mkdir(parents=True, exist_ok=True)
    (proj / "src" / "new.py").write_text("existing\n")
    e = _rp_entry_for_create(proj, "src/new.py", "new-content\n")
    seed_record([e], accepted=True)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(
            AssertionError("must not prompt")),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 1
    assert "already exists" in capsys.readouterr().err
    assert submitted == []
    assert (proj / "src" / "new.py").read_text() == "existing\n"


def test_repair_proposal_integrity_fields_preserved(
    proj, monkeypatch, capsys
):
    """Proposal entries from repair_plan_to_proposal carry all
    integrity binding fields through the apply flow."""
    submitted = []
    drive(monkeypatch, proj, submitted)
    e = _rp_entry_for_replace(
        proj, "src/app.py", "orig-app\n", "new-app\n",
        plan_id="plan-42",
        step_fingerprint="fp-42",
        step_order=3,
        evidence_ids=["ev-a", "ev-b"],
        root_cause="Off-by-one error.",
        modification_type="replace",
    )
    seed_record([e], accepted=True)
    digest = exec_mod.proposal_digest(
        journal()["proposal"]["files"]
    )
    responses = iter([
        f"APPLY 5 {digest}",      # main confirmation
        "REPLACE 5 src/app.py",   # operation-specific confirmation
    ])
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": next(responses),
    )
    assert cli_module.main(["tasks", "apply", "5"]) == 0
    # Integrity fields are preserved in the journal record
    data = journal()
    assert data["apply"]["state"] == "applied"
    stored = data["proposal"]["files"][0]
    assert stored["plan_id"] == "plan-42"
    assert stored["step_fingerprint"] == "fp-42"
    assert stored["step_order"] == 3
    assert stored["evidence"] == ["ev-a", "ev-b"]
    assert stored["root_cause"] == "Off-by-one error."
    assert stored["modification_type"] == "replace"
