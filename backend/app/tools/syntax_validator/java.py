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


class JavaSyntaxValidator(
    SyntaxLanguageValidator
):
    """Validate Java source using the Java compiler."""

    @property
    def language(self) -> str:
        return "java"

    @property
    def extensions(self) -> tuple[str, ...]:
        return (".java",)

    def validate(
        self,
        path: Path,
        source: str,
    ) -> dict[str, Any]:
        """Validate Java source without modifying the project."""

        javac = ExternalToolRunner.find("javac")

        if javac is None:
            raise RuntimeError(
                "Java syntax validation requires "
                "the Java compiler (javac)."
            )

        with tempfile.TemporaryDirectory(
            prefix="devactive-java-"
        ) as temp_dir:
            output_dir = Path(temp_dir)


        result = ExternalToolRunner.run(
            javac,
            [
                "-d",
                str(output_dir),
                str(path),
            ],
            timeout=20,
        )
            # except subprocess.TimeoutExpired as exc:
            #     raise RuntimeError(
            #         "Java syntax validation timed out."
            #     ) from exc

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
            or "Java compilation validation failed."
        )

        return {
            "valid": False,
            "language": self.language,
            "file": str(path),
            "error": {
                "type": "JavaError",
                "message": message,
            },
        }