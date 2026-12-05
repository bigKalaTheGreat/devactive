"""Local project discovery (Stage 3.3).

Directory listings only: marker file *names* are matched, but no
file is ever opened and no code is executed. Results are metadata
(name, path, technologies, markers, timestamp) for cloud sync.

Project-file discovery (Stage 3.4+): bounded, deterministic scanning of
files inside an already-selected project root for Source of Truth
candidate enumeration. No file contents are uploaded during discovery;
only metadata (relative path, size, SHA-256, type, mtime) is reported.
"""

from __future__ import annotations

import hashlib
import os
import stat
from datetime import datetime, timezone

from devactive.execution import (
    ExecutionError,
    _read_regular_nosymlink_via_parent,
)

MARKER_TECHNOLOGIES = {
    "pyproject.toml": "python",
    "requirements.txt": "python",
    "package.json": "node",
    "go.mod": "go",
    "Cargo.toml": "rust",
    "pom.xml": "java",
    "composer.json": "php",
}

# Presence markers that do not imply a language.
PRESENCE_MARKERS = (".git",)

EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".next",
        ".venv",
        "venv",
        "vendor",
        "dist",
        "build",
        "__pycache__",
        ".cache",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "target",
        "bin",
        "obj",
        ".idea",
        ".vscode",
    }
)

# Sensitive file basenames/patterns that must not be submitted as
# Source of Truth authority without explicit, safe handling.
SENSITIVE_FILE_PATTERNS = frozenset(
    {
        ".env",
        ".env.local",
        ".env.development",
        ".env.production",
        ".env.test",
        ".env.example",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "id_rsa.pub",
        "id_dsa.pub",
        "id_ecdsa.pub",
        "id_ed25519.pub",
        "private.key",
        "private.pem",
        "secret.key",
        "service-account.json",
        ".aws/credentials",
        ".netrc",
        ".pgpass",
        ".my.cnf",
    }
)

MAX_DEPTH = 6
MAX_PROJECTS = 200

# File discovery limits for Source of Truth candidate enumeration.
MAX_DISCOVER_FILES = 1000
MAX_DISCOVER_FILE_BYTES = 10_000_000  # 10 MB per file


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _within_root(real: str, root_real: str) -> bool:
    return real == root_real or real.startswith(root_real + os.sep)


def _is_sensitive_path(path: str) -> bool:
    """Return True if ``path`` refers to a sensitive file that should
    not be automatically submitted as Source of Truth authority."""
    basename = os.path.basename(path).lower()
    if basename in SENSITIVE_FILE_PATTERNS:
        return True
    lower = path.lower()
    # Exclude anything under .aws, .ssh, config/credentials directories.
    sensitive_dirs = (".aws/", ".ssh/", "/credentials", "/secrets/")
    return any(d in lower for d in sensitive_dirs)


def discover_projects(roots: list[str]) -> list[dict]:
    """Scan configured roots for marker-based project metadata."""
    found: dict[str, dict] = {}
    for root in roots:
        try:
            root_real = os.path.realpath(root)
        except OSError:
            continue
        if not os.path.isdir(root_real):
            continue
        stack: list[tuple[str, int]] = [(root_real, 0)]
        while stack and len(found) < MAX_PROJECTS:
            current, depth = stack.pop()
            if depth > MAX_DEPTH:
                continue
            try:
                entries = os.listdir(current)
            except OSError:
                continue
            names = set(entries)
            markers = sorted(
                m
                for m in list(MARKER_TECHNOLOGIES) + list(PRESENCE_MARKERS)
                if m in names
            )
            if markers:
                technologies = sorted(
                    {
                        MARKER_TECHNOLOGIES[m]
                        for m in markers
                        if m in MARKER_TECHNOLOGIES
                    }
                )
                key = os.path.realpath(current)
                if key not in found:
                    found[key] = {
                        "name": os.path.basename(key) or key,
                        "local_path": key,
                        "technologies": technologies,
                        "markers": markers,
                        "discovered_at": _utcnow_iso(),
                    }
            if depth >= MAX_DEPTH:
                continue
            for entry in entries:
                if entry in EXCLUDED_DIRS:
                    continue
                full = os.path.join(current, entry)
                try:
                    if not os.path.isdir(full):
                        continue
                    # Never follow a symlink that escapes its root.
                    real = os.path.realpath(full)
                    if not _within_root(real, root_real):
                        continue
                except OSError:
                    continue
                stack.append((full, depth + 1))
    return sorted(found.values(), key=lambda p: p["local_path"])


def discover_project_files(
    root: str,
    *,
    max_files: int = MAX_DISCOVER_FILES,
    max_file_bytes: int = MAX_DISCOVER_FILE_BYTES,
    exclude_sensitive: bool = True,
    hash_content: bool = True,
) -> list[dict]:
    """Discover candidate Source of Truth files inside ``root``.

    Performs a bounded, deterministic walk of ``root`` and returns
    metadata for each regular file discovered. File contents are read
    locally (the CLI has filesystem access) only to compute the content
    SHA-256 and detect binary files; contents are never uploaded during
    discovery. The actual bytes are submitted separately, at approval
    time, through the verified submission endpoint.

    Symlinks are reported but never followed during discovery. Files
    that escape the project root are rejected fail closed.

    Parameters
    ----------
    root:
        Project root directory. Must be an absolute, real path.
    max_files:
        Maximum number of files to report; discovery stops early when
        exceeded.
    max_file_bytes:
        Files larger than this are reported with ``oversized=True`` and
        are not eligible for Source of Truth registration via discovery.
    exclude_sensitive:
        When True, sensitive files (env files, keys, credentials) are
        reported with ``sensitive=True`` and are not eligible for
        automatic Source of Truth registration.
    hash_content:
        When True, compute the content SHA-256 for files within the
        size limit. When False, only the path fingerprint is reported.

    Returns
    -------
    list of dicts, each with keys:
        path (relative, normalized), size (bytes), type (extension),
        mtime (ISO-8601), sensitive (bool), oversized (bool),
        binary (bool), content_sha256 (SHA-256 of file bytes, or empty
        string when not hashed/oversized/binary), path_sha256 (SHA-256
        of the normalized relative path string),
        discovery_timestamp (ISO-8601).
    """
    try:
        root_real = os.path.realpath(root)
    except OSError:
        return []
    if not os.path.isdir(root_real):
        return []

    discovered: list[dict] = []
    stack: list[tuple[str, int]] = [(root_real, 0)]
    discovery_timestamp = _utcnow_iso()

    while stack and len(discovered) < max_files:
        current, depth = stack.pop()
        if depth > MAX_DEPTH:
            continue
        try:
            entries = sorted(os.listdir(current))
        except OSError:
            continue
        for entry in entries:
            if len(discovered) >= max_files:
                break
            if entry in EXCLUDED_DIRS:
                continue
            full = os.path.join(current, entry)
            try:
                # Use lstat to avoid following symlinks during discovery.
                st = os.lstat(full)
            except OSError:
                continue
            # Symlinks are reported but never followed during discovery.
            if stat.S_ISLNK(st.st_mode):
                continue
            if stat.S_ISDIR(st.st_mode):
                real = os.path.realpath(full)
                if not _within_root(real, root_real):
                    continue
                stack.append((full, depth + 1))
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            rel = os.path.relpath(full, root_real)
            normalized = rel.replace(os.sep, "/")
            if _is_sensitive_path(normalized):
                sensitive = True
            else:
                sensitive = False
            oversized = st.st_size > max_file_bytes
            content_sha256 = ""
            binary = False
            if hash_content and not oversized:
                try:
                    data = _read_regular_nosymlink_via_parent(
                        full, max_file_bytes + 1
                    )
                except (OSError, ExecutionError):
                    # Cannot read the file (symlink, non-regular, or
                    # path-swap between validation and read): report as
                    # unavailable rather than silently treating it as
                    # unchanged/eligible.
                    binary = True
                    data = b""
                if data:
                    try:
                        data.decode("utf-8")
                    except UnicodeDecodeError:
                        binary = True
                    if not binary and len(data) <= max_file_bytes:
                        content_sha256 = hashlib.sha256(data).hexdigest()
            discovered.append(
                {
                    "path": normalized,
                    "size": st.st_size,
                    "type": os.path.splitext(entry)[1].lstrip(".") or "",
                    "mtime": datetime.fromtimestamp(
                        st.st_mtime, tz=timezone.utc
                    ).isoformat(),
                    "sensitive": sensitive,
                    "oversized": oversized,
                    "binary": binary,
                    "content_sha256": content_sha256,
                    "path_sha256": hashlib.sha256(
                        normalized.encode("utf-8")
                    ).hexdigest(),
                    "discovery_timestamp": discovery_timestamp,
                }
            )
    return sorted(discovered, key=lambda f: f["path"])
