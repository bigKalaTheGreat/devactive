from __future__ import annotations

from app.tools.syntax_validator.runner import (
    ExternalToolRunner,
)
import tempfile
from pathlib import Path
from typing import Any

from app.tools.syntax_validator.base import (
    SyntaxLanguageValidator,
)


class KotlinSyntaxValidator(
    SyntaxLanguageValidator
):
    """Validate Kotlin source using the Kotlin compiler."""

    @property
    def language(self) -> str:
        return "kotlin"

    @property
    def extensions(self) -> tuple[str, ...]:
        return (".kt", ".kts")

    def validate(
        self,
        path: Path,
        source: str,
    ) -> dict[str, Any]:
        """Validate Kotlin source without modifying the project."""

        compiler = ExternalToolRunner.find("kotlinc")

        if compiler is None:
            raise RuntimeError(
                "Kotlin syntax validation requires "
                "the Kotlin compiler (kotlinc)."
            )

        with tempfile.TemporaryDirectory(
            prefix="devactive-kotlin-"
        ) as temp_dir:
            output_dir = Path(temp_dir)

            result = ExternalToolRunner.run(
            compiler,
            [
                str(path),
                "-d",
                str(output_dir),
            ],
            timeout=30,
        )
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
            or "Kotlin compilation validation failed."
        )

        return {
            "valid": False,
            "language": self.language,
            "file": str(path),
            "error": {
                "type": "KotlinError",
                "message": message,
            },
        }