from __future__ import annotations

from pathlib import Path

from app.tools.base import BaseTool, ToolResult


class ProjectSearchTool(BaseTool):
    """
    Search project files without modifying the project.
    """

    IGNORED_DIRECTORIES = {
        ".git",
        ".venv",
        ".venv-1",
        "venv",
        "env",
        "__pycache__",
        "node_modules",
        ".next",
        "dist",
        "build",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".idea",
        ".vscode",
        "coverage",
        "target",
        "bin",
        "obj",
        ".gradle",
        ".cargo",
        ".tox",
        ".eggs",
        ".build",
        ".swiftpm",
        "DerivedData",
        "vendor",
        "deps",
        "_build",
        ".dart_tool",
        "cmake-build-debug",
        "cmake-build-release",
    }

    MAX_RESULTS = 200

    @property
    def name(self) -> str:
        return "project_search"

    @property
    def description(self) -> str:
        return (
            "Search project files for filenames or text patterns. "
            "This tool is read-only."
        )

    async def execute(
        self,
        query: str,
        root: str | None = None,
        search_content: bool = True,
        max_results: int = 50,
        **kwargs,
    ) -> ToolResult:

        if not query or not query.strip():
            return ToolResult(
                success=False,
                data=None,
                error="Search query cannot be empty.",
            )

        if max_results < 1:
            return ToolResult(
                success=False,
                data=None,
                error="max_results must be greater than 0.",
            )

        max_results = min(
            max_results,
            self.MAX_RESULTS,
        )

        try:
            project_root = (
                Path(root).resolve()
                if root
                else Path.cwd().resolve()
            )

            if not project_root.exists():
                return ToolResult(
                    success=False,
                    data=None,
                    error=(
                        f"Project directory does not exist: "
                        f"{project_root}"
                    ),
                )

            if not project_root.is_dir():
                return ToolResult(
                    success=False,
                    data=None,
                    error=(
                        f"Project root is not a directory: "
                        f"{project_root}"
                    ),
                )

            query = query.strip()

            results = []

            for path in self._walk(project_root):

                if len(results) >= max_results:
                    break

                relative_path = path.relative_to(
                    project_root
                )

                path_text = str(
                    relative_path
                ).replace("\\", "/")

                filename_match = (
                    query.lower()
                    in path.name.lower()
                )

                content_matches = []

                if (
                    search_content
                    and not filename_match
                ):
                    content_matches = (
                        self._search_file(
                            path,
                            query,
                        )
                    )

                if filename_match or content_matches:
                    results.append(
                        {
                            "path": path_text,
                            "filename_match": filename_match,
                            "matches": content_matches,
                        }
                    )

            return ToolResult(
                success=True,
                data={
                    "query": query,
                    "result_count": len(results),
                    "results": results,
                },
            )

        except Exception as exc:
            return ToolResult(
                success=False,
                data=None,
                error=f"Project search failed: {exc}",
            )

    def _walk(
        self,
        root: Path,
    ):
        for path in root.rglob("*"):

            if not path.is_file():
                continue

            if any(
                part in self.IGNORED_DIRECTORIES
                for part in path.parts
            ):
                continue

            yield path

    @staticmethod
    def _search_file(
        path: Path,
        query: str,
    ) -> list[dict]:

        try:
            if path.stat().st_size > 1_000_000:
                return []

            content = path.read_text(
                encoding="utf-8"
            )

        except (
            OSError,
            UnicodeDecodeError,
        ):
            return []

        query_lower = query.lower()

        matches = []

        for line_number, line in enumerate(
            content.splitlines(),
            start=1,
        ):

            if query_lower in line.lower():
                matches.append(
                    {
                        "line": line_number,
                        "content": line,
                    }
                )

                if len(matches) >= 20:
                    break

        return matches