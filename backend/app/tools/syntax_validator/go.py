from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from app.tools.syntax_validator.base import (
    SyntaxLanguageValidator,
)


class GoSyntaxValidator(
    SyntaxLanguageValidator
):
    """Validate Go source using the Go compiler toolchain."""

    @property
    def language(self) -> str:
        return "go"

    @property
    def extensions(self) -> tuple[str, ...]:
        return (".go",)

    def validate(
        self,
        path: Path,
        source: str,
    ) -> dict[str, Any]:
        """
        Validate Go source without executing the program.

        Uses `go tool compile` so validation is performed
        by the Go toolchain itself.
        """

        go = shutil.which("go")

        if go is None:
            raise RuntimeError(
                "Go syntax validation requires the Go toolchain."
            )

        # Direct object output into an isolated temp dir so validation
        # never drops .o artifacts into the project or server directory.
        try:
            with tempfile.TemporaryDirectory(
                prefix="devactive-go-"
            ) as temp_dir:
                result = subprocess.run(
                    [
                        go,
                        "tool",
                        "compile",
                        "-e",
                        "-o",
                        str(Path(temp_dir) / "out.o"),
                        str(path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                "Go syntax validation timed out."
            ) from exc

        if result.returncode == 0:
            return {
                "valid": True,
                "language": self.language,
                "file": str(path),
                "error": None,
            }

        message = (
            result.stderr.strip()
            or result.stdout.strip()
            or "Go compilation validation failed."
        )

        return {
            "valid": False,
            "language": self.language,
            "file": str(path),
            "error": {
                "type": "GoError",
                "message": message,
            },
        }