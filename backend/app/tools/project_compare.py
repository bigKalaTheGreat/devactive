from __future__ import annotations

import hashlib
from pathlib import Path

from app.tools.base import BaseTool, ToolResult


class ProjectCompareTool(BaseTool):
    """
    Compare two project files without modifying them.
    """

    MAX_FILE_SIZE = 2_000_000

    @property
    def name(self) -> str:
        return "project_compare"

    @property
    def description(self) -> str:
        return (
            "Compare two project files and determine whether their "
            "contents are identical or different. This tool is read-only."
        )

    async def execute(
        self,
        path_a: str,
        path_b: str,
        root: str | None = None,
        **kwargs,
    ) -> ToolResult:

        if not path_a or not path_a.strip():
            return ToolResult(
                success=False,
                data=None,
                error="First file path cannot be empty.",
            )

        if not path_b or not path_b.strip():
            return ToolResult(
                success=False,
                data=None,
                error="Second file path cannot be empty.",
            )

        try:
            project_root = (
                Path(root).resolve()
                if root
                else Path.cwd().resolve()
            )

            file_a = self._resolve_path(
                path_a,
                project_root,
            )

            file_b = self._resolve_path(
                path_b,
                project_root,
            )

            if file_a is None:
                return ToolResult(
                    success=False,
                    data=None,
                    error=(
                        "First file is outside "
                        "the project root."
                    ),
                )

            if file_b is None:
                return ToolResult(
                    success=False,
                    data=None,
                    error=(
                        "Second file is outside "
                        "the project root."
                    ),
                )

            for file in (file_a, file_b):

                if not file.exists():
                    return ToolResult(
                        success=False,
                        data=None,
                        error=(
                            f"File does not exist: "
                            f"{file}"
                        ),
                    )

                if not file.is_file():
                    return ToolResult(
                        success=False,
                        data=None,
                        error=(
                            f"Path is not a file: "
                            f"{file}"
                        ),
                    )

                if (
                    file.stat().st_size
                    > self.MAX_FILE_SIZE
                ):
                    return ToolResult(
                        success=False,
                        data=None,
                        error=(
                            f"File is too large: "
                            f"{file}"
                        ),
                    )

            content_a = file_a.read_text(
                encoding="utf-8"
            )

            content_b = file_b.read_text(
                encoding="utf-8"
            )

            hash_a = self._hash(content_a)
            hash_b = self._hash(content_b)

            identical = (
                content_a == content_b
            )

            return ToolResult(
                success=True,
                data={
                    "file_a": str(
                        file_a.relative_to(
                            project_root
                        )
                    ),
                    "file_b": str(
                        file_b.relative_to(
                            project_root
                        )
                    ),
                    "identical": identical,
                    "hash_a": hash_a,
                    "hash_b": hash_b,
                    "lines_a": len(
                        content_a.splitlines()
                    ),
                    "lines_b": len(
                        content_b.splitlines()
                    ),
                },
            )

        except UnicodeDecodeError:
            return ToolResult(
                success=False,
                data=None,
                error=(
                    "One of the files is not "
                    "valid UTF-8 text."
                ),
            )

        except Exception as exc:
            return ToolResult(
                success=False,
                data=None,
                error=(
                    f"Project comparison failed: "
                    f"{exc}"
                ),
            )

    @staticmethod
    def _resolve_path(
        path: str,
        project_root: Path,
    ) -> Path | None:

        target = Path(path)

        if not target.is_absolute():
            target = project_root / target

        target = target.resolve()

        try:
            target.relative_to(
                project_root
            )
        except ValueError:
            return None

        return target

    @staticmethod
    def _hash(content: str) -> str:
        return hashlib.sha256(
            content.encode("utf-8")
        ).hexdigest()