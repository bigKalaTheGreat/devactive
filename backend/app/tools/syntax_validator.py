from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from app.tools.base import BaseTool, ToolResult


class SyntaxValidatorTool(BaseTool):
    """Validate source-code syntax without modifying the project."""

    @property
    def name(self) -> str:
        return "syntax_validator"

    @property
    def description(self) -> str:
        return (
            "Validate source-code syntax and report parser errors "
            "without modifying project files."
        )

    async def execute(
        self,
        *,
        root: str,
        file: str,
        language: str | None = None,
        **kwargs: Any,
    ) -> ToolResult:

        project_root = Path(root).resolve()
        target = Path(file)

        if not target.is_absolute():
            target = project_root / target

        target = target.resolve()

        try:
            target.relative_to(project_root)
        except ValueError:
            return ToolResult(
                success=False,
                data=None,
                error="File is outside the project root.",
            )

        if not target.exists():
            return ToolResult(
                success=False,
                data=None,
                error=f"File does not exist: {file}",
            )

        if not target.is_file():
            return ToolResult(
                success=False,
                data=None,
                error=f"Path is not a file: {file}",
            )

        detected_language = (
            language or self._detect_language(target)
        ).lower()

        if detected_language != "python":
            return ToolResult(
                success=False,
                data=None,
                error=(
                    f"Unsupported syntax language: "
                    f"{detected_language}"
                ),
            )

        return self._validate_python(target)

    def _validate_python(
        self,
        path: Path,
    ) -> ToolResult:

        try:
            source = path.read_text(
                encoding="utf-8"
            )
        except (OSError, UnicodeDecodeError) as exc:
            return ToolResult(
                success=False,
                data=None,
                error=f"Unable to read file: {exc}",
            )

        try:
            ast.parse(
                source,
                filename=str(path),
            )
        except SyntaxError as exc:
            return ToolResult(
                success=True,
                data={
                    "valid": False,
                    "language": "python",
                    "file": str(path),
                    "error": {
                        "type": "SyntaxError",
                        "message": exc.msg,
                        "line": exc.lineno,
                        "column": exc.offset,
                        "text": exc.text.strip()
                        if exc.text
                        else None,
                    },
                },
                error=None,
            )

        return ToolResult(
            success=True,
            data={
                "valid": True,
                "language": "python",
                "file": str(path),
                "error": None,
            },
            error=None,
        )

    def _detect_language(
        self,
        path: Path,
    ) -> str:

        extension_map = {
            ".py": "python",
        }

        return extension_map.get(
            path.suffix.lower(),
            "",
        )