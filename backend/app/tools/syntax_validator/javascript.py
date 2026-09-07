from __future__ import annotations

from app.tools.syntax_validator.runner import (
    ExternalToolRunner,
)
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

        node = ExternalToolRunner.find("node")

        if node is None:
            raise RuntimeError(
                "JavaScript syntax validation requires Node.js."
            )

        result = ExternalToolRunner.run(
            node,
            [
                "--check",
                str(path),
            ],
            timeout=10,
        )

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