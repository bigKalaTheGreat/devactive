from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.tools.syntax_validator.base import (
    SyntaxLanguageValidator,
)


class TypeScriptSyntaxValidator(
    SyntaxLanguageValidator
):
    """Validate TypeScript using a project or system compiler."""

    @property
    def language(self) -> str:
        return "typescript"

    @property
    def extensions(self) -> tuple[str, ...]:
        return (
            ".ts",
            ".tsx",
        )

    def validate(
        self,
        path: Path,
        source: str,
    ) -> dict[str, Any]:
        """
        Validate TypeScript using an available compiler.

        This method is kept compatible with the base validator
        interface. Project-aware validation should use
        validate_with_compiler().
        """

        compiler = shutil.which("tsc")

        if compiler is None:
            raise RuntimeError(
                "TypeScript syntax validation requires "
                "the TypeScript compiler (tsc), "
                "but it is not installed."
            )

        return self.validate_with_compiler(
            path,
            compiler,
        )

    def find_compiler(
        self,
        path: Path,
        project_root: Path,
    ) -> Path | str | None:
        """
        Find a TypeScript compiler.

        Search order:

        1. node_modules/.bin/tsc next to the source file
        2. node_modules/.bin/tsc in parent directories
        3. system tsc on PATH

        The search never escapes project_root.
        """

        path = path.resolve()
        project_root = project_root.resolve()

        current = path.parent

        try:
            current.relative_to(project_root)
        except ValueError:
            return None

        while True:
            local_tsc = (
                current
                / "node_modules"
                / ".bin"
                / "tsc"
            )

            if local_tsc.is_file():
                return local_tsc

            if current == project_root:
                break

            parent = current.parent

            if parent == current:
                break

            try:
                parent.relative_to(project_root)
            except ValueError:
                break

            current = parent

        return shutil.which("tsc")

    def validate_with_compiler(
        self,
        path: Path,
        compiler: Path | str,
    ) -> dict[str, Any]:
        """
        Validate TypeScript without emitting JavaScript.

        Note:
        tsc may report both syntax and type/configuration
        diagnostics. The result therefore uses TypeScriptError
        rather than claiming every compiler error is a syntax error.
        """

        try:
            result = subprocess.run(
                [
                    str(compiler),
                    "--noEmit",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                "TypeScript validation timed out."
            ) from exc

        if result.returncode == 0:
            return {
                "valid": True,
                "language": self.language,
                "file": str(path),
                "error": None,
            }

        message = (
            result.stdout.strip()
            or result.stderr.strip()
            or "TypeScript validation failed."
        )

        return {
            "valid": False,
            "language": self.language,
            "file": str(path),
            "error": {
                "type": "TypeScriptError",
                "message": message,
            },
        }