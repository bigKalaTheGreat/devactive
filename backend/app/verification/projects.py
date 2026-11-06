"""Stage 2 hardening — authorized project roots.

Directory existence is not authorization. A verification run may only
inspect a project root that resolves inside a server-registered root
(``settings.verification_project_roots``, comma-separated absolute
directories). Everything else — arbitrary OS directories, other
users' checkouts, deployment and configuration directories — is
rejected before any file is read.

An empty allowlist authorizes nothing: runs are refused until the
operator registers at least one project root. See
``backend/docs/verification-stage2.md`` and ``backend/.env.example``.
"""

from __future__ import annotations

from pathlib import Path


class ProjectNotAuthorizedError(ValueError):
    """Raised when a project root is outside all authorized roots."""


def authorized_roots(raw: str | None) -> list[Path]:
    """Parse the allowlist setting into resolved directories."""
    roots: list[Path] = []
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        roots.append(Path(entry).expanduser())
    return roots


def resolve_authorized_root(
    requested: str | None,
    *,
    allowlist: str | None,
) -> str:
    """Resolve a run's project root against the authorized roots.

    Returns the resolved root as a string. Raises
    ``ProjectNotAuthorizedError`` when no roots are configured or the
    requested root (default: server working directory) falls outside
    every configured root. Raises ``ValueError`` when the path does
    not exist or is not a directory.
    """
    roots = authorized_roots(allowlist)
    candidate = (
        Path(requested).expanduser()
        if requested
        else Path.cwd()
    )
    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise ValueError(f"Invalid project_root: {exc}") from exc
    if not resolved.exists() or not resolved.is_dir():
        raise ValueError("project_root must be an existing directory.")
    for root in roots:
        try:
            resolved.relative_to(root.resolve())
            return str(resolved)
        except (OSError, ValueError):
            continue
    if not roots:
        raise ProjectNotAuthorizedError(
            "No authorized project roots are configured. "
            "Set VERIFICATION_PROJECT_ROOTS to register at least one."
        )
    raise ProjectNotAuthorizedError(
        "project_root is outside the authorized project roots."
    )
