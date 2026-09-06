from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .models import SourceFile


@dataclass(frozen=True)
class CodeMetrics:
    """Aggregated metrics describing a project's codebase."""

    source_files: int
    test_files: int
    total_lines: int
    total_functions: int
    total_classes: int
    total_imports: int
    test_ratio: float

    @property
    def production_files(self) -> int:
        return self.source_files - self.test_files


class MetricsCalculator:
    """
    Calculates project-level metrics from analyzed source files.

    This class is read-only and does not inspect the filesystem.
    """

    def calculate(
        self,
        source_files: Sequence[SourceFile],
    ) -> CodeMetrics:
        source_files_count = len(source_files)

        test_files_count = sum(
            1
            for source_file in source_files
            if source_file.is_test
        )

        total_lines = sum(
            source_file.lines
            for source_file in source_files
        )

        total_functions = sum(
            len(source_file.functions)
            for source_file in source_files
        )

        total_classes = sum(
            len(source_file.classes)
            for source_file in source_files
        )

        total_imports = sum(
            len(source_file.imports)
            for source_file in source_files
        )

        test_ratio = (
            test_files_count / source_files_count
            if source_files_count
            else 0.0
        )

        return CodeMetrics(
            source_files=source_files_count,
            test_files=test_files_count,
            total_lines=total_lines,
            total_functions=total_functions,
            total_classes=total_classes,
            total_imports=total_imports,
            test_ratio=round(test_ratio, 4),
        )