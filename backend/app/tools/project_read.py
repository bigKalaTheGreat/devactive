from __future__ import annotations

from pathlib import Path

from app.tools.base import BaseTool, ToolResult


class ProjectReadTool(BaseTool):
    """
    Safely read source files inside the active project.

    This tool is strictly read-only.
    """

    MAX_FILE_SIZE = 1_000_000

    @property
    def name(self) -> str:
        return "project_read"

    @property
    def description(self) -> str:
        return (
            "Read a project file and return its contents with line numbers. "
            "This tool is read-only and cannot modify files."
        )

    async def execute(
        self,
        path: str,
        root: str | None = None,
        start_line: int = 1,
        max_lines: int = 500,
        **kwargs,
    ) -> ToolResult:

        if not path or not path.strip():
            return ToolResult(
                success=False,
                data=None,
                error="File path cannot be empty.",
            )

        if start_line < 1:
            return ToolResult(
                success=False,
                data=None,
                error="start_line must be greater than or equal to 1.",
            )

        if max_lines < 1:
            return ToolResult(
                success=False,
                data=None,
                error="max_lines must be greater than 0.",
            )

        try:
            project_root = (
                Path(root).resolve()
                if root
                else Path.cwd().resolve()
            )

            target = Path(path)

            if not target.is_absolute():
                target = project_root / target

            target = target.resolve()

            if not self._is_inside_project(
                target,
                project_root,
            ):
                return ToolResult(
                    success=False,
                    data=None,
                    error=(
                        "Access denied: requested file is "
                        "outside the project root."
                    ),
                )

            if not target.exists():
                return ToolResult(
                    success=False,
                    data=None,
                    error=(
                        f"Project file does not exist: "
                        f"{target}"
                    ),
                )

            if not target.is_file():
                return ToolResult(
                    success=False,
                    data=None,
                    error=(
                        f"Requested path is not a file: "
                        f"{target}"
                    ),
                )

            file_size = target.stat().st_size

            if file_size > self.MAX_FILE_SIZE:
                return ToolResult(
                    success=False,
                    data=None,
                    error=(
                        f"File is too large to read safely: "
                        f"{file_size} bytes. "
                        f"Maximum allowed size is "
                        f"{self.MAX_FILE_SIZE} bytes."
                    ),
                )

            try:
                content = target.read_text(
                    encoding="utf-8"
                )
            except UnicodeDecodeError:
                return ToolResult(
                    success=False,
                    data=None,
                    error=(
                        "File is not valid UTF-8 text "
                        "and cannot be read by this tool."
                    ),
                )

            lines = content.splitlines()

            start_index = start_line - 1
            selected_lines = lines[
                start_index:start_index + max_lines
            ]

            numbered_lines = [
                {
                    "line": start_line + index,
                    "content": line,
                }
                for index, line in enumerate(
                    selected_lines
                )
            ]

            return ToolResult(
                success=True,
                data={
                    "path": str(
                        target.relative_to(project_root)
                    ),
                    "absolute_path": str(target),
                    "start_line": start_line,
                    "end_line": (
                        start_line
                        + len(selected_lines)
                        - 1
                        if selected_lines
                        else start_line
                    ),
                    "total_lines": len(lines),
                    "size_bytes": file_size,
                    "lines": numbered_lines,
                },
            )

        except Exception as exc:
            return ToolResult(
                success=False,
                data=None,
                error=f"Failed to read project file: {exc}",
            )

    @staticmethod
    def _is_inside_project(
        target: Path,
        project_root: Path,
    ) -> bool:

        try:
            target.relative_to(project_root)
            return True
        except ValueError:
            return False