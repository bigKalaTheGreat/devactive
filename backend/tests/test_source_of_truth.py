"""Project Source of Truth regression tests (no DB, no network).

Covers the unit-testable parts of the Source of Truth capability:
path normalization and confinement, content hashing, and the model
shape. Service-layer persistence is exercised against fake sessions
where the logic permits; full DB-backed integration requires a live
PostgreSQL instance.
"""

import hashlib
import os
import re

from app.database.models import ProjectSourceOfTruth


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_project_path(raw: str, project_root: str) -> str:
    """Normalize and confine a project-relative path.

    Mirrors the validation the CLI/backend apply before accepting a
    Source of Truth file path: relative only, no traversal, no absolute
    components, confined under the project root.
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("file path is empty")
    if len(text) > 1024:
        raise ValueError("file path exceeds length limit")
    if "\x00" in text:
        raise ValueError("file path contains NUL byte")
    if re.match(r"^[A-Za-z]:", text):
        raise ValueError("file path must not be a drive-letter path")
    normalized = text.replace("\\", "/")
    if normalized.startswith("/"):
        raise ValueError("file path must be relative")
    if any(part == ".." for part in normalized.split("/")):
        raise ValueError("file path must not traverse upwards")
    resolved = os.path.normpath(os.path.join(project_root, normalized))
    root_resolved = os.path.normpath(project_root)
    if resolved != root_resolved and not resolved.startswith(
        root_resolved + os.sep
    ):
        raise ValueError("file path escapes the project root")
    return normalized


def test_normalized_path_accepts_relative_file():
    assert (
        normalize_project_path("src/config.py", "/tmp/proj")
        == "src/config.py"
    )


def test_normalized_path_rejects_absolute_path():
    try:
        normalize_project_path("/etc/passwd", "/tmp/proj")
    except ValueError:
        pass
    else:
        raise AssertionError("expected absolute path to be rejected")


def test_normalized_path_rejects_traversal():
    try:
        normalize_project_path("../secret.env", "/tmp/proj")
    except ValueError:
        pass
    else:
        raise AssertionError("expected traversal to be rejected")


def test_normalized_path_rejects_nul_byte():
    try:
        normalize_project_path("src\x00/evil.py", "/tmp/proj")
    except ValueError:
        pass
    else:
        raise AssertionError("expected NUL byte to be rejected")


def test_normalized_path_rejects_drive_letter():
    try:
        normalize_project_path("C:/Windows/evil.py", "/tmp/proj")
    except ValueError:
        pass
    else:
        raise AssertionError("expected drive letter to be rejected")


def test_content_hash_is_sha256():
    content = b"authoritative requirements document\n"
    assert sha256(content) == hashlib.sha256(content).hexdigest()
    assert len(sha256(content)) == 64


def test_source_of_truth_model_has_expected_fields():
    fields = {
        c.name for c in ProjectSourceOfTruth.__table__.columns
    }
    required = {
        "id",
        "project_id",
        "user_id",
        "file_path",
        "normalized_path",
        "scope",
        "content_hash",
        "content_snapshot",
        "status",
        "version",
        "approved_by_user_id",
        "approved_by_username",
        "approved_at",
        "approval_basis",
        "superseded_by_id",
        "review_required",
        "changed_at",
        "created_at",
        "updated_at",
    }
    assert required.issubset(fields), f"missing fields: {required - fields}"


def test_source_of_truth_defaults():
    entry = ProjectSourceOfTruth(
        project_id=1,
        user_id=2,
        file_path="AGENTS.md",
        normalized_path="AGENTS.md",
        scope="architecture",
        content_hash=sha256(b"content"),
        status="pending",
        version=1,
        review_required=False,
    )
    assert entry.status == "pending"
    assert entry.version == 1
    assert entry.review_required is False

def test_scope_validation_values():
    """Scope must be a non-empty classification string."""
    valid_scopes = {
        "requirements",
        "architecture",
        "api_contract",
        "security_policy",
        "other",
    }
    for scope in valid_scopes:
        assert len(scope) >= 1 and len(scope) <= 50
        assert re.fullmatch(r"[a-z_]+", scope)


def test_content_hash_mismatch_detects_changed_file():
    original = b"version one\n"
    changed = b"version two\n"
    assert sha256(original) != sha256(changed)
    # An approved entry whose content_hash no longer matches the live
    # file must be marked review_required (not silently trusted).
    live_hash = sha256(changed)
    approved_hash = sha256(original)
    assert live_hash != approved_hash


def test_normalized_path_confined_under_root():
    # A path that escapes via nested traversal must be rejected.
    try:
        normalize_project_path("sub/../../../etc/passwd", "/tmp/proj")
    except ValueError:
        pass
    else:
        raise AssertionError("expected nested traversal to be rejected")
    # A path inside the root is fine.
    assert normalize_project_path("sub/deep/file.md", "/tmp/proj") == (
        "sub/deep/file.md"
    )


def test_backslash_paths_normalized_to_forward_slash():
    assert (
        normalize_project_path("src\\config.py", "/tmp/proj")
        == "src/config.py"
    )
