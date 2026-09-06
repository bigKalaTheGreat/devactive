from __future__ import annotations

from pathlib import Path

from app.ai.tools.project_intelligence.builder import (
    ProjectIntelligenceBuilder,
)
from app.tools.base import BaseTool, ToolResult


class ProjectIntelligenceTool(BaseTool):
    """
    DevActive tool for understanding an arbitrary software project.

    This tool is read-only.

    It combines:
        - dependency analysis
        - technology detection
        - code analysis
        - architectural signals
        - code hotspots

    It does not modify project files.
    """

    @property
    def name(self) -> str:
        return "project_intelligence"

    @property
    def description(self) -> str:
        return (
            "Analyze a software project and return structured intelligence "
            "about its ecosystems, languages, frameworks, libraries, "
            "dependencies, code structure, entry points, architectural "
            "signals, and code hotspots. This tool is read-only."
        )

    async def execute(
        self,
        root: str | None = None,
        **kwargs,
    ) -> ToolResult:
        """
        Analyze a project.

        Args:
            root:
                Project root directory. If omitted, the current
                working directory is used.
        """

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

            builder = ProjectIntelligenceBuilder(
                project_root
            )

            result = builder.build()

            return ToolResult(
                success=result.get("success", False),
                data=result.get("context"),
                error=None,
            )

        except Exception as exc:
            return ToolResult(
                success=False,
                data=None,
                error=str(exc),
            )