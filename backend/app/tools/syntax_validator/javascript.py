from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.tools.syntax_validator.base import (
    SyntaxLanguageValidator,
)


class JavaScriptSyntaxValidator(
    SyntaxLanguageValidator
):
    """Validate JavaScript syntax using Node.js."""

    @property
    def language(self) -> str:
        return "javascript"

    @property
    def extensions(self) -> tuple[str, ...]:
        return (
            ".js",
            ".jsx",
            ".mjs",
            ".cjs",
        )

    def validate(
        self,
        path: Path,
        source: str,
    ) -> dict[str, Any]:

        node = shutil.which("node")

        if node is None:
            raise RuntimeError(
                "JavaScript syntax validation requires Node.js."
            )

        try:
            result = subprocess.run(
                [
                    node,
                    "--check",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                "JavaScript syntax validation timed out."
            ) from exc

        if result.returncode == 0:
            return {
                "valid": True,
                "language": self.language,
                "file": str(path),
                "error": None,
            }

        return {
            "valid": False,
            "language": self.language,
            "file": str(path),
            "error": {
                "type": "SyntaxError",
                "message": (
                    result.stderr.strip()
                    or "JavaScript syntax error."
                ),
            },
        }