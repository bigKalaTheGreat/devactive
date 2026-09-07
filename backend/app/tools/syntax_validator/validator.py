from __future__ import annotations

from pathlib import Path
from typing import Any
from app.tools.syntax_validator.java import (
    JavaSyntaxValidator,
)
from app.tools.syntax_validator.kotlin import (
    KotlinSyntaxValidator,
)

from app.tools.base import BaseTool, ToolResult
from app.tools.syntax_validator.base import (
    SyntaxLanguageValidator,
)
from app.tools.syntax_validator.python import (
    PythonSyntaxValidator,
)
from app.tools.syntax_validator.javascript import (
    JavaScriptSyntaxValidator,
)
from app.tools.syntax_validator.typescript import (
    TypeScriptSyntaxValidator,
)
from app.tools.syntax_validator.go import (
    GoSyntaxValidator,
)
from app.tools.syntax_validator.rust import (
    RustSyntaxValidator,
)


class SyntaxValidatorTool(BaseTool):
    """Validate source-code syntax across supported languages."""

    def __init__(self) -> None:
        self._validators: list[
            SyntaxLanguageValidator
        ] = [
            PythonSyntaxValidator(),
            JavaScriptSyntaxValidator(),
            TypeScriptSyntaxValidator(),
            GoSyntaxValidator(),
            RustSyntaxValidator(),
            JavaSyntaxValidator(),
            KotlinSyntaxValidator(),
        ]

        self._extension_map: dict[
            str,
            SyntaxLanguageValidator,
        ] = {}

        for validator in self._validators:
            for extension in validator.extensions:
                self._extension_map[
                    extension.lower()
                ] = validator

    @property
    def name(self) -> str:
        return "syntax_validator"

    @property
    def description(self) -> str:
        return (
            "Validate source-code syntax across "
            "supported programming languages without "
            "modifying project files."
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

        validator = self._resolve_validator(
            target,
            language,
        )

        if validator is None:
            detected_language = (
                language
                or target.suffix.lower()
                or "unknown"
            )

            return ToolResult(
                success=False,
                data=None,
                error=(
                    "Unsupported syntax language: "
                    f"{detected_language}"
                ),
            )

        try:
            source = target.read_text(
                encoding="utf-8"
            )
        except (OSError, UnicodeDecodeError) as exc:
            return ToolResult(
                success=False,
                data=None,
                error=f"Unable to read file: {exc}",
            )

        try:
            if isinstance(
                validator,
                TypeScriptSyntaxValidator,
            ):
                compiler = validator.find_compiler(
                    target,
                    project_root,
                )

                if compiler is None:
                    return ToolResult(
                        success=False,
                        data=None,
                        error=(
                            "TypeScript compiler is not available. "
                            "Install TypeScript locally in the project "
                            "or make 'tsc' available on PATH."
                        ),
                    )

                result = validator.validate_with_compiler(
                    target,
                    compiler,
                )

            else:
                result = validator.validate(
                    target,
                    source,
                )

        except Exception as exc:
            return ToolResult(
                success=False,
                data=None,
                error=(
                    "Syntax validator failed: "
                    f"{exc}"
                ),
            )

        return ToolResult(
            success=True,
            data=result,
            error=None,
        )
    
    def _resolve_validator(
        self,
        path: Path,
        language: str | None,
    ) -> SyntaxLanguageValidator | None:

        if language:
            normalized = language.lower()

            for validator in self._validators:
                if validator.language == normalized:
                    return validator

        return self._extension_map.get(
            path.suffix.lower()
        )