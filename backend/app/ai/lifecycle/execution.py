"""Supervised AgentExecutor adapter (Agent Console).

The lifecycle reuses ``AgentExecutor.execute()`` as its execution
engine without copying the fix pipeline. Because the executor acts
on the process working directory and publishes (commit/push/PR) on
success, every call through this adapter is supervised:

1. The requested project root must resolve inside the existing
   server allowlist (``VERIFICATION_PROJECT_ROOTS``) via the
   existing project-authorization mechanism. Anything else is
   rejected before the executor runs — a user-supplied path is
   never proof of authorization.
2. Executions are serialized through a global lock: the adapter
   temporarily adopts the authorized root as the working directory
   and restores it afterwards. No two supervised executions can
   interleave their directory changes.
3. A wall-clock timeout bounds every execution (asyncio.wait_for).
4. Git publishing (commit/push/PR creation) is disabled by default
   and only enabled when ``agent_publish_enabled`` is set. The
   adapter shadows the executor's publish method for the duration
   of the call — no executor internals are modified.
5. All persisted output is secret-redacted.

The adapter returns facts (text, duration, timeout flag, changed
files). It never invents file changes or test results.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.verification.projects import resolve_authorized_root
from app.verification.runner import redact_secrets


_execution_lock = asyncio.Lock()


def _collect_changed_files(root: Path, limit: int = 200) -> list[str]:
    """Read-only git status snapshot of the executed project."""
    try:
        process = subprocess.run(
            ["git", "status", "--short"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception:
        return []
    if process.returncode != 0:
        return []
    files: list[str] = []
    for line in process.stdout.splitlines():
        name = line[3:].strip().strip('"')
        if name:
            files.append(name)
        if len(files) >= limit:
            break
    return files


async def run_supervised(
    *,
    execute_coro_factory,
    project_root: str,
    timeout_s: float | None = None,
    publish: bool | None = None,
) -> dict[str, Any]:
    """Run one executor coroutine under supervision.

    ``execute_coro_factory`` is a zero-argument callable returning
    the awaitable to run (usually a bound ``AgentExecutor.execute``
    call). Keeping the coroutine construction outside lets tests
    substitute deterministic fakes without touching the executor.
    """
    root = resolve_authorized_root(
        project_root,
        allowlist=settings.verification_project_roots,
    )
    timeout = (
        timeout_s
        if timeout_s is not None
        else float(settings.agent_execution_timeout_seconds)
    )
    publish_enabled = (
        publish
        if publish is not None
        else bool(settings.agent_publish_enabled)
    )

    from app.ai.agent.executor import agent_executor

    async with _execution_lock:
        previous_cwd = Path.cwd()
        original_publish = agent_executor._publish_changes
        if not publish_enabled:

            def _publish_disabled(*args: Any, **kwargs: Any) -> str:
                return (
                    "Publishing is disabled by server policy: no "
                    "commit, push, or pull request was created. "
                    "Changes remain in the working directory."
                )

            agent_executor._publish_changes = _publish_disabled  # type: ignore[method-assign]
        os.chdir(root)
        started = time.monotonic()
        timed_out = False
        result_text = ""
        error: str | None = None
        try:
            try:
                result = await asyncio.wait_for(
                    execute_coro_factory(), timeout=timeout
                )
            except asyncio.TimeoutError:
                timed_out = True
                error = (
                    f"Execution exceeded the {timeout:g}s timeout "
                    "and was stopped."
                )
            else:
                result_text = (
                    result if isinstance(result, str) else ""
                )
        except Exception as exc:  # never let adapter errors escape raw
            error = f"{type(exc).__name__}: {exc}"
        finally:
            duration_s = time.monotonic() - started
            try:
                os.chdir(previous_cwd)
            except Exception:
                pass
            agent_executor._publish_changes = original_publish
        changed_files = _collect_changed_files(root)
        return {
            "result_text": redact_secrets(result_text),
            "error": redact_secrets(error) if error else None,
            "timed_out": timed_out,
            "duration_s": duration_s,
            "project_root": str(root),
            "publish_enabled": publish_enabled,
            "changed_files": changed_files,
        }
