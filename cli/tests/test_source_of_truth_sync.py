"""Focused tests for bulk Source of Truth change synchronization.

These exercise ``cmd_source_of_truth_sync`` with a mocked authenticated
API and real temporary files, without a live backend or database. They
verify that the CLI reads actual current bytes, computes SHA-256
hashes, rejects symlinks and unsafe paths, and distinguishes unchanged
/ changed / missing / unavailable files.
"""

import hashlib
import os
import types

import pytest

import devactive.api as api_module
from devactive import cli as cli_module


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _Captured:
    def __init__(self):
        self.items = None
        self.kwargs = None


def _install_monkeys(monkeypatch, root, entries, capture):
    """Monkeypatch config, credentials, and the authenticated API."""
    monkeypatch.setattr(
        cli_module,
        "load_config",
        lambda: {"api_url": "http://test.example", "device": {"device_uuid": "dev-1"}},
    )
    monkeypatch.setattr(cli_module, "get_secret", lambda uuid: "secret-1")

    def list_projects(api_url, device_uuid, secret):
        assert device_uuid == "dev-1"
        assert secret == "secret-1"
        return [
            {
                "id": "1",
                "status": "authorized",
                "local_path": str(root),
                "name": "proj",
            }
        ]

    monkeypatch.setattr(api_module, "list_device_projects", list_projects)

    def get_approved(api_url, device_uuid, secret, project_id):
        assert project_id == 1
        return entries

    monkeypatch.setattr(
        api_module, "get_approved_source_of_truth", get_approved
    )

    def sync_verified(api_url, device_uuid, secret, project_id, items):
        capture.items = items
        capture.kwargs = {
            "api_url": api_url,
            "device_uuid": device_uuid,
            "secret": secret,
            "project_id": project_id,
        }
        return {
            "approved_current": 0,
            "review_required": 0,
            "missing": 0,
            "unavailable": 0,
            "entries": [],
        }

    monkeypatch.setattr(
        api_module, "sync_source_of_truth_verified", sync_verified
    )


def _write(root, rel, content):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(content)
    return path


def _entries(paths):
    return [
        {
            "id": i + 1,
            "project_id": 1,
            "normalized_path": rel,
            "content_hash": "",
            "status": "approved",
            "version": 1,
        }
        for i, rel in enumerate(paths)
    ]


def test_sync_unchanged(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    content = b"authoritative requirements\n"
    _write(root, "REQUIREMENTS.md", content)
    entries = _entries(["REQUIREMENTS.md"])
    entries[0]["content_hash"] = _sha(content)
    capture = _Captured()
    _install_monkeys(monkeypatch, root, entries, capture)

    rc = cli_module.cmd_source_of_truth_sync("1")
    assert rc == 0
    assert capture.items is not None
    assert len(capture.items) == 1
    item = capture.items[0]
    assert item["normalized_path"] == "REQUIREMENTS.md"
    assert item["status"] == "current"
    assert item["current_hash"] == _sha(content)


def test_sync_changed(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    original = b"version one\n"
    changed = b"version two\n"
    _write(root, "CHANGELOG.md", changed)
    entries = _entries(["CHANGELOG.md"])
    entries[0]["content_hash"] = _sha(original)  # approved hash is stale
    capture = _Captured()
    _install_monkeys(monkeypatch, root, entries, capture)

    rc = cli_module.cmd_source_of_truth_sync("1")
    assert rc == 0
    item = capture.items[0]
    assert item["status"] == "current"
    # The CLI must hash the ACTUAL current bytes, not the approved hash.
    assert item["current_hash"] == _sha(changed)
    assert item["current_hash"] != _sha(original)


def test_sync_missing(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    # File never created: previously approved but now absent.
    entries = _entries(["GONE.md"])
    capture = _Captured()
    _install_monkeys(monkeypatch, root, entries, capture)

    rc = cli_module.cmd_source_of_truth_sync("1")
    assert rc == 0
    item = capture.items[0]
    assert item["status"] == "missing"
    assert item["current_hash"] is None


def test_sync_unavailable_permissions(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    # A directory cannot be opened as a file -> unavailable (not missing).
    os.mkdir(os.path.join(root, "subdir"))
    entries = _entries(["subdir"])
    capture = _Captured()
    _install_monkeys(monkeypatch, root, entries, capture)

    rc = cli_module.cmd_source_of_truth_sync("1")
    assert rc == 0
    item = capture.items[0]
    assert item["status"] == "unavailable"
    assert item["current_hash"] is None


def test_sync_symlink_substitution_refused(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("leaked\n", encoding="utf-8")
    # Symlink inside the project pointing at a file.
    os.symlink(os.path.join(outside, "secret.txt"), os.path.join(root, "link.out"))
    entries = _entries(["link.out"])
    capture = _Captured()
    _install_monkeys(monkeypatch, root, entries, capture)

    rc = cli_module.cmd_source_of_truth_sync("1")
    assert rc == 0
    item = capture.items[0]
    # Symlinks are never followed: reported unavailable, not hashed.
    assert item["status"] == "unavailable"
    assert item["current_hash"] is None


def test_sync_symlink_escape_outside_root(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "evil.env").write_text("SECRET=x\n", encoding="utf-8")
    # A traversal path resolves outside the project root.
    entries = _entries(["../outside/evil.env"])
    capture = _Captured()
    _install_monkeys(monkeypatch, root, entries, capture)

    rc = cli_module.cmd_source_of_truth_sync("1")
    assert rc == 0
    item = capture.items[0]
    assert item["status"] == "unavailable"
    assert item["current_hash"] is None


def test_sync_sensitive_file_unavailable(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    _write(root, ".env", b"SECRET=x\n")
    entries = _entries([".env"])
    capture = _Captured()
    _install_monkeys(monkeypatch, root, entries, capture)

    rc = cli_module.cmd_source_of_truth_sync("1")
    assert rc == 0
    item = capture.items[0]
    assert item["status"] == "unavailable"
    assert item["current_hash"] is None


def test_sync_binary_file_unavailable(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    _write(root, "data.bin", bytes(range(256)))
    entries = _entries(["data.bin"])
    capture = _Captured()
    _install_monkeys(monkeypatch, root, entries, capture)

    rc = cli_module.cmd_source_of_truth_sync("1")
    assert rc == 0
    item = capture.items[0]
    assert item["status"] == "unavailable"
    assert item["current_hash"] is None


def test_sync_multiple_entries_independent(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    keep = b"stable\n"
    alt = b"different\n"
    _write(root, "keep.md", keep)
    _write(root, "alt.md", alt)
    entries = _entries(["keep.md", "alt.md"])
    entries[0]["content_hash"] = _sha(keep)      # unchanged
    entries[1]["content_hash"] = _sha(b"stale\n")  # changed
    capture = _Captured()
    _install_monkeys(monkeypatch, root, entries, capture)

    rc = cli_module.cmd_source_of_truth_sync("1")
    assert rc == 0
    by_path = {i["normalized_path"]: i for i in capture.items}
    assert set(by_path) == {"keep.md", "alt.md"}
    assert by_path["keep.md"]["status"] == "current"
    assert by_path["keep.md"]["current_hash"] == _sha(keep)
    assert by_path["alt.md"]["status"] == "current"
    assert by_path["alt.md"]["current_hash"] == _sha(alt)
    assert by_path["alt.md"]["current_hash"] != entries[1]["content_hash"]
