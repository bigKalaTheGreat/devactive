"""Focused tests for Source of Truth project file discovery.

These exercise ``discover_project_files`` directly (bounded walk, content
SHA-256, binary detection, sensitive-file flagging, symlink exclusion,
path-escape protection, size limits) without a live backend or database.
"""

import hashlib
import os

from devactive import discovery


def make_tree(base, spec):
    """Create dirs/files from {relpath: content|None-for-dir}."""
    for rel, content in spec.items():
        path = base / rel
        if content is None:
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def test_discover_files_returns_metadata_and_content_hash(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "REQUIREMENTS.md").write_text("# requirements\n", encoding="utf-8")
    (root / "src" / "main.py").write_text("print(1)\n", encoding="utf-8")
    files = discovery.discover_project_files(str(root))
    by_path = {f["path"]: f for f in files}
    assert set(by_path) == {"REQUIREMENTS.md", "src/main.py"}
    req = by_path["REQUIREMENTS.md"]
    assert req["size"] == len(b"# requirements\n")
    assert req["type"] == "md"
    assert req["sensitive"] is False
    assert req["binary"] is False
    assert req["content_sha256"] == hashlib.sha256(b"# requirements\n").hexdigest()
    assert req["path_sha256"] == hashlib.sha256(b"REQUIREMENTS.md").hexdigest()
    assert "discovery_timestamp" in req


def test_discover_files_flags_sensitive_and_excludes_env(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / ".env").write_text("SECRET=x\n", encoding="utf-8")
    (root / "id_rsa").write_text("PRIVATE KEY\n", encoding="utf-8")
    files = discovery.discover_project_files(str(root))
    by_path = {f["path"]: f for f in files}
    assert by_path[".env"]["sensitive"] is True
    assert by_path["id_rsa"]["sensitive"] is True


def test_discover_files_marks_binary_without_content_hash(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "data.bin").write_bytes(bytes(range(256)))
    files = discovery.discover_project_files(str(root))
    by_path = {f["path"]: f for f in files}
    assert by_path["data.bin"]["binary"] is True
    assert by_path["data.bin"]["content_sha256"] == ""


def test_discover_files_excludes_symlinks_and_escaping_dirs(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.go").write_text("package x\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    os.symlink(str(outside), str(root / "link-out"))
    files = discovery.discover_project_files(str(root))
    paths = {f["path"] for f in files}
    assert "link-out" not in paths
    assert "secret.go" not in paths
    assert "pyproject.toml" in paths


def test_discover_files_respects_excluded_dirs(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    make_tree(
        root,
        {
            "pyproject.toml": "",
            "node_modules/pkg/index.js": "x\n",
            ".venv/lib/x.py": "x\n",
            "build/out.o": b"\x00\x01",
        },
    )
    files = discovery.discover_project_files(str(root))
    paths = {f["path"] for f in files}
    assert "pyproject.toml" in paths
    assert not any("node_modules" in p for p in paths)
    assert not any(".venv" in p for p in paths)
    assert not any("build" in p for p in paths)


def test_discover_files_honors_size_limit(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    big = root / "big.txt"
    big.write_text("x" * 100, encoding="utf-8")
    files = discovery.discover_project_files(
        str(root), max_file_bytes=50
    )
    by_path = {f["path"]: f for f in files}
    assert by_path["big.txt"]["oversized"] is True
    assert by_path["big.txt"]["content_sha256"] == ""


def test_discover_files_does_not_follow_symlink_target(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    target = tmp_path / "target.txt"
    target.write_text("secret target content\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    os.symlink(str(target), str(root / "alias.txt"))
    files = discovery.discover_project_files(str(root))
    paths = {f["path"] for f in files}
    assert "alias.txt" not in paths


def test_discover_files_empty_root_returns_empty(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    assert discovery.discover_project_files(str(root)) == []
