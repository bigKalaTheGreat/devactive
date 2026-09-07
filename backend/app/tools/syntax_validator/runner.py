from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class ExternalToolResult:
    """Result from an external validation tool."""

    returncode: int
    stdout: str
    stderr: str


class ExternalToolRunner:
    """Safely resolve and execute external development tools."""

    @staticmethod
    def find(executable: str) -> str | None:
        """Find an executable available on PATH."""
        return shutil.which(executable)

    @staticmethod
    def run(
        executable: str | Path,
        args: list[str],
        *,
        timeout: int = 20,
        cwd: Path | None = None,
    ) -> ExternalToolResult:
        """
        Execute an external development tool.

        The caller is responsible for ensuring that the command
        itself is safe. This runner never invokes a shell.
        """

        try:
            result = subprocess.run(
                [str(executable), *args],
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=str(cwd) if cwd else None,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                "External tool execution timed out."
            ) from exc
        except OSError as exc:
            raise RuntimeError(
                f"Unable to execute external tool: {exc}"
            ) from exc

        return ExternalToolResult(
            returncode=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
        )