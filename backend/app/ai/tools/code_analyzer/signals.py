from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .models import SourceFile


@dataclass(frozen=True)
class ArchitecturalSignal:
    type: str
    severity: str
    file: str | None
    message: str


class ArchitecturalSignalDetector:
    """
    Detects architectural and maintainability signals from
    already-analyzed source files.

    This class is read-only. It does not modify files and does
    not execute project code.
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
    ) -> list[ArchitecturalSignal]:
        signals: list[ArchitecturalSignal] = []

        for source_file in source_files:
            file = relative_path(source_file.path)

            if source_file.lines >= self.VERY_LARGE_FILE_THRESHOLD:
                signals.append(
                    ArchitecturalSignal(
                        type="very_large_file",
                        severity="high",
                        file=file,
                        message=(
                            f"{file} contains {source_file.lines} lines "
                            "and may be difficult to maintain."
                        ),
                    )
                )

            elif source_file.lines >= self.LARGE_FILE_THRESHOLD:
                signals.append(
                    ArchitecturalSignal(
                        type="large_file",
                        severity="medium",
                        file=file,
                        message=(
                            f"{file} contains {source_file.lines} lines "
                            "and may be a maintenance hotspot."
                        ),
                    )
                )

            if len(source_file.functions) >= self.FUNCTION_DENSE_THRESHOLD:
                signals.append(
                    ArchitecturalSignal(
                        type="function_dense",
                        severity="medium",
                        file=file,
                        message=(
                            f"{file} contains "
                            f"{len(source_file.functions)} functions."
                        ),
                    )
                )

            if len(source_file.classes) >= self.CLASS_DENSE_THRESHOLD:
                signals.append(
                    ArchitecturalSignal(
                        type="class_dense",
                        severity="medium",
                        file=file,
                        message=(
                            f"{file} contains "
                            f"{len(source_file.classes)} classes."
                        ),
                    )
                )

            if len(source_file.imports) >= self.IMPORT_HEAVY_THRESHOLD:
                signals.append(
                    ArchitecturalSignal(
                        type="import_heavy",
                        severity="medium",
                        file=file,
                        message=(
                            f"{file} contains "
                            f"{len(source_file.imports)} imports "
                            "and may have high coupling."
                        ),
                    )
                )

        return signals