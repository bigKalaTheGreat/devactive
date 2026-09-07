from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from app.tools.syntax_validator.base import (
    SyntaxLanguageValidator,
)


class PythonSyntaxValidator(
    SyntaxLanguageValidator
):
    """Validate Python syntax using the Python AST parser."""

    @property
    def language(self) -> str:
        return "python"

    @property
    def extensions(self) -> tuple[str, ...]:
        return (".py",)

    def validate(
        self,
        path: Path,
        source: str,
    ) -> dict[str, Any]:

        try:
            ast.parse(
                source,
                filename=str(path),
            )
        except SyntaxError as exc:
            return {
                "valid": False,
                "language": self.language,
                "file": str(path),
                "error": {
                    "type": "SyntaxError",
                    "message": exc.msg,
                    "line": exc.lineno,
                    "column": exc.offset,
                    "text": (
                        exc.text.strip()
                        if exc.text
                        else None
                    ),
                },
            }

        return {
            "valid": True,
            "language": self.language,
            "file": str(path),
            "error": None,
        }