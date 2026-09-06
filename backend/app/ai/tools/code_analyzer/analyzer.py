from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import CodeAnalysis, CodeIssue
from .rules import CODE_MARKERS, LARGE_FILE_THRESHOLD
from .scanner import ProjectScanner
from .structure import CodeStructureParser
from .metrics import MetricsCalculator
from .signals import ArchitecturalSignalDetector
from .hotspots import HotspotDetector


class CodeAnalyzer:
    """
    Read-only analyzer for understanding a project's code structure.

    The analyzer does not modify files, install dependencies,
    execute project code, or make recommendations.

    It collects structured information that can later be
    consumed by the AI agent.
    """

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.scanner = ProjectScanner(self.root)
        self.structure_parser = CodeStructureParser()
        self.metrics_calculator = MetricsCalculator()
        self.signal_detector = ArchitecturalSignalDetector()
        self.hotspot_detector = HotspotDetector()

    def analyze(self) -> dict[str, Any]:
        source_files = self.scanner.scan()
        directories = self.scanner.directories()
        entry_points = self.scanner.entry_points()

        analysis = CodeAnalysis(
            project_root=self.root,
            source_files=source_files,
            entry_points=entry_points,
            directories=directories,
        )

        for source_file in source_files:
            self._analyze_file(
                source_file.path,
                analysis,
            )

        metrics = self.metrics_calculator.calculate(
            analysis.source_files
        )
        signals = self.signal_detector.detect(
            analysis.source_files,
            self._relative_path,
        )
        hotspots = self.hotspot_detector.detect(
                analysis.source_files,
                self._relative_path,
            )

        return self._serialize(
            analysis,
            metrics,
            signals,
            hotspots,
        )

    def _analyze_file(
        self,
        path: Path,
        analysis: CodeAnalysis,
    ) -> None:
        source_file = next(
            (
                source
                for source in analysis.source_files
                if source.path == path
            ),
            None,
        )

        if source_file is None:
            return

        structure = self.structure_parser.parse(
            path,
            source_file.language,
        )

        source_file.imports = structure["imports"]
        source_file.functions = structure["functions"]
        source_file.classes = structure["classes"]

        try:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return

        lines = text.splitlines()

        for line_number, line in enumerate(
            lines,
            start=1,
        ):
            self._detect_markers(
                path,
                line_number,
                line,
                analysis,
            )

    def _detect_markers(
        self,
        path: Path,
        line_number: int,
        line: str,
        analysis: CodeAnalysis,
    ) -> None:
        stripped = line.lstrip()

        comment_prefixes = (
            "#",
            "//",
            "/*",
            "*",
            "REM ",
            "--",
        )

        if not stripped.startswith(comment_prefixes):
            return

        upper_line = stripped.upper()

        for marker, description in CODE_MARKERS.items():
            if marker not in upper_line:
                continue

            analysis.issues.append(
                CodeIssue(
                    type=marker.lower(),
                    file=self._relative_path(path),
                    line=line_number,
                    message=description,
                )
            )

    def _serialize(
        self,
        analysis: CodeAnalysis,
        metrics,
        signals,
        hotspots,
    ) -> dict[str, Any]:
        languages = sorted(
            {
                source_file.language
                for source_file in analysis.source_files
                if source_file.language
            }
        )

        large_files = [
            {
                "file": self._relative_path(
                    source_file.path
                ),
                "lines": source_file.lines,
            }
            for source_file in analysis.source_files
            if source_file.lines >= LARGE_FILE_THRESHOLD
        ]

        files = [
            {
                "file": self._relative_path(
                    source_file.path
                ),
                "language": source_file.language,
                "lines": source_file.lines,
                "is_test": source_file.is_test,
                "imports": source_file.imports,
                "functions": source_file.functions,
                "classes": source_file.classes,
            }
            for source_file in analysis.source_files
        ]
        architectural_signals = [
            {
                "type": signal.type,
                "severity": signal.severity,
                "file": signal.file,
                "message": signal.message,
            }
            for signal in signals
        ]
        code_hotspots = [
            {
                "file": hotspot.file,
                "score": hotspot.score,
                "severity": hotspot.severity,
                "reasons": hotspot.reasons,
            }
            for hotspot in hotspots
        ]

        return {
            "success": True,
            "project_root": str(
                analysis.project_root
            ),
            "summary": {
                "source_files": metrics.source_files,
                "test_files": metrics.test_files,
                "production_files": metrics.production_files,
                "total_lines": metrics.total_lines,
                "total_functions": metrics.total_functions,
                "total_classes": metrics.total_classes,
                "total_imports": metrics.total_imports,
                "test_ratio": metrics.test_ratio,
                "directories": len(
                    analysis.directories
                ),
                "entry_points": len(
                    analysis.entry_points
                ),
                "issues": len(
                    analysis.issues
                ),
                "large_files": len(
                    large_files
                ),
            },
            "languages": languages,
            "entry_points": [
                self._relative_path(path)
                for path in analysis.entry_points
            ],
            "large_files": large_files,
            "architectural_signals": architectural_signals,
            "hotspots": code_hotspots,
            "issues": [
                {
                    "type": issue.type,
                    "file": issue.file,
                    "line": issue.line,
                    "message": issue.message,
                }
                for issue in analysis.issues
            ],
            "files": files,
        }

    def _relative_path(
        self,
        path: Path,
    ) -> str:
        try:
            return str(
                path.resolve().relative_to(
                    self.root
                )
            )
        except ValueError:
            return str(path)