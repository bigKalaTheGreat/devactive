from __future__ import annotations

from pathlib import Path
from typing import Any

from app.ai.tools.code_analyzer.analyzer import CodeAnalyzer
from app.ai.tools.dependency_audit.auditor import DependencyAuditor
from app.ai.tools.technology_detector.detector import TechnologyDetector

from .models import ProjectContext


class ProjectIntelligenceBuilder:
    """
    Builds a unified understanding of a software project.

    This class orchestrates existing read-only analyzers.
    It does not modify project files.
    """

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

        self.dependency_auditor = DependencyAuditor(
            self.root
        )

        self.technology_detector = TechnologyDetector(
            self.root
        )

        self.code_analyzer = CodeAnalyzer(
            self.root
        )

    def build(self) -> dict[str, Any]:
        dependency_result = (
            self.dependency_auditor.audit()
        )

        technology_result = (
            self.technology_detector.detect()
        )

        code_result = self.code_analyzer.analyze()

        context = ProjectContext(
            project_root=self.root,

            ecosystems=dependency_result.get(
                "ecosystems",
                [],
            ),

            languages=technology_result.get(
                "technologies",
                {},
            ).get(
                "languages",
                [],
            ),

            frameworks=technology_result.get(
                "technologies",
                {},
            ).get(
                "frameworks",
                [],
            ),

            libraries=technology_result.get(
                "technologies",
                {},
            ).get(
                "libraries",
                [],
            ),

            tools=technology_result.get(
                "technologies",
                {},
            ).get(
                "tools",
                [],
            ),

            dependency_summary={
                "success": dependency_result.get(
                    "success",
                    False,
                ),
                "summary": dependency_result.get(
                    "summary",
                    {},
                ),
                "projects": dependency_result.get(
                    "projects",
                    [],
                ),
            },

            code_summary=code_result.get(
                "summary",
                {},
            ),

            entry_points=code_result.get(
                "entry_points",
                [],
            ),

            architectural_signals=code_result.get(
                "architectural_signals",
                [],
            ),

            hotspots=code_result.get(
                "hotspots",
                [],
            ),

            files=code_result.get(
                "files",
                [],
            ),
        )

        return {
            "success": True,
            "context": context.to_dict(),
        }