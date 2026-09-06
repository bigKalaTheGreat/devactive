from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .models import SourceFile


@dataclass(frozen=True)
class CodeHotspot:
    file: str
    score: int
    severity: str
    reasons: list[str]


class HotspotDetector:
    """
    Combines structural characteristics into a deterministic
    hotspot score.

    Read-only: this class does not modify or execute project code.
    """

    LARGE_FILE_THRESHOLD = 500
    VERY_LARGE_FILE_THRESHOLD = 1000

    FUNCTION_DENSE_THRESHOLD = 20
    CLASS_DENSE_THRESHOLD = 10
    IMPORT_HEAVY_THRESHOLD = 20

    def detect(
        self,
        source_files: Sequence[SourceFile],
        relative_path,
    ) -> list[CodeHotspot]:
        hotspots: list[CodeHotspot] = []

        for source_file in source_files:
            score = 0
            reasons: list[str] = []

            if source_file.lines >= self.VERY_LARGE_FILE_THRESHOLD:
                score += 5
                reasons.append(
                    f"{source_file.lines} lines"
                )
            elif source_file.lines >= self.LARGE_FILE_THRESHOLD:
                score += 2
                reasons.append(
                    f"{source_file.lines} lines"
                )

            function_count = len(source_file.functions)

            if function_count >= self.FUNCTION_DENSE_THRESHOLD:
                score += 3
                reasons.append(
                    f"{function_count} functions"
                )

            class_count = len(source_file.classes)

            if class_count >= self.CLASS_DENSE_THRESHOLD:
                score += 2
                reasons.append(
                    f"{class_count} classes"
                )

            import_count = len(source_file.imports)

            if import_count >= self.IMPORT_HEAVY_THRESHOLD:
                score += 2
                reasons.append(
                    f"{import_count} imports"
                )

            if score == 0:
                continue

            severity = self._severity(score)

            hotspots.append(
                CodeHotspot(
                    file=relative_path(source_file.path),
                    score=score,
                    severity=severity,
                    reasons=reasons,
                )
            )

        return sorted(
            hotspots,
            key=lambda hotspot: (
                -hotspot.score,
                hotspot.file.lower(),
            ),
        )

    def _severity(self, score: int) -> str:
        if score >= 7:
            return "high"

        if score >= 4:
            return "medium"

        return "low"