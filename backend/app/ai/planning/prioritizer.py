from __future__ import annotations

from typing import Any


class FindingPrioritizer:
    """
    Prioritizes project intelligence findings.

    This class is deterministic. It does not modify files
    and does not ask the AI to make arbitrary decisions.
    """

    SEVERITY_WEIGHT = {
        "critical": 4,
        "high": 3,
        "medium": 2,
        "low": 1,
    }

    def prioritize(
        self,
        findings: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        return sorted(
            findings,
            key=self._sort_key,
        )

    def _sort_key(
        self,
        finding: dict[str, Any],
    ) -> tuple[int, str]:
        severity = str(
            finding.get(
                "severity",
                "low",
            )
        ).lower()

        weight = self.SEVERITY_WEIGHT.get(
            severity,
            1,
        )

        file = str(
            finding.get(
                "file",
                "",
            )
        ).lower()

        return (
            -weight,
            file,
        )