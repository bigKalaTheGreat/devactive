from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import EngineeringPlan, PlanStep
from .prioritizer import FindingPrioritizer


class EngineeringPlanner:
    """
    Converts ProjectContext into a safe engineering plan.

    The planner is read-only.

    It does not:
        - modify files
        - execute commands
        - install dependencies
        - create branches
        - commit changes
        - push changes
        - create pull requests
    """

    def __init__(
        self,
        root: str | Path,
    ):
        self.root = Path(root).resolve()
        self.prioritizer = FindingPrioritizer()

    def plan(
        self,
        project_context: dict[str, Any],
        objective: str = "Improve project reliability",
    ) -> dict[str, Any]:

        findings = self._collect_findings(
            project_context
        )

        findings = self.prioritizer.prioritize(
            findings
        )

        steps = self._build_steps(
            findings
        )

        warnings = self._build_warnings(
            project_context
        )

        priority = self._determine_priority(
            findings
        )

        plan = EngineeringPlan(
            project_root=str(self.root),
            objective=objective,
            priority=priority,
            steps=steps,
            warnings=warnings,
        )

        return {
            "success": True,
            "plan": plan.to_dict(),
            "findings": findings,
        }

    def _collect_findings(
        self,
        context: dict[str, Any],
    ) -> list[dict[str, Any]]:

        findings: list[dict[str, Any]] = []

        for issue in context.get(
            "issues",
            [],
        ):
            findings.append(
                {
                    "type": issue.get(
                        "type",
                        "code_issue",
                    ),
                    "severity": "high",
                    "file": issue.get(
                        "file",
                        "",
                    ),
                    "message": issue.get(
                        "message",
                        "",
                    ),
                }
            )

        for signal in context.get(
            "architectural_signals",
            [],
        ):
            findings.append(
                {
                    "type": signal.get(
                        "type",
                        "architectural_signal",
                    ),
                    "severity": signal.get(
                        "severity",
                        "medium",
                    ),
                    "file": signal.get(
                        "file",
                        "",
                    ),
                    "message": signal.get(
                        "message",
                        "",
                    ),
                }
            )

        for hotspot in context.get(
            "hotspots",
            [],
        ):
            findings.append(
                {
                    "type": "code_hotspot",
                    "severity": hotspot.get(
                        "severity",
                        "low",
                    ),
                    "file": hotspot.get(
                        "file",
                        "",
                    ),
                    "message": (
                        "Code hotspot: "
                        + ", ".join(
                            hotspot.get(
                                "reasons",
                                [],
                            )
                        )
                    ),
                    "score": hotspot.get(
                        "score",
                        0,
                    ),
                }
            )

        findings.extend(
            self._collect_migration_findings(
                context
            )
        )

        return findings

    def _collect_migration_findings(
        self,
        context: dict[str, Any],
    ) -> list[dict[str, Any]]:

        findings: list[dict[str, Any]] = []

        files = context.get(
            "files",
            [],
        )

        if not isinstance(files, list):
            return findings

        migration_files: list[str] = []

        for item in files:
            if isinstance(item, str):
                path = item

            elif isinstance(item, dict):
                path = (
                    item.get("path")
                    or item.get("file")
                    or item.get("file_path")
                    or ""
                )

            else:
                continue

            if not isinstance(path, str):
                continue

            lowered = path.lower()

            if not lowered.endswith(".py"):
                continue

            if (
                "alembic" in lowered
                or "migration" in lowered
                or "versions" in lowered
            ):
                migration_files.append(path)

        if migration_files:
            findings.append(
                {
                    "type": "migration_issue",
                    "severity": "medium",
                    "file": migration_files[0],
                    "message": (
                        "Migration files were detected and "
                        "should be investigated for migration "
                        "structure and consistency."
                    ),
                    "migration_files": migration_files,
                }
            )

        return findings

    def _build_steps(
        self,
        findings: list[dict[str, Any]],
    ) -> list[PlanStep]:

        steps: list[PlanStep] = []

        for index, finding in enumerate(
            findings,
            start=1,
        ):

            file = finding.get(
                "file"
            )

            finding_type = finding.get(
                "type",
                "unknown",
            )

            message = finding.get(
                "message",
                "",
            )

            action = self._action_for_finding(
                finding_type
            )

            steps.append(
                PlanStep(
                    order=index,
                    action=action,
                    target=file,
                    reason=message,
                    priority=finding.get(
                        "severity",
                        "medium",
                    ),
                    evidence=[
                        finding_type,
                    ],
                )
            )

        return steps

    def _action_for_finding(
        self,
        finding_type: str,
    ) -> str:

        if finding_type in {
            "todo",
            "fixme",
            "hack",
            "xxx",
        }:
            return "inspect_source"

        if finding_type in {
            "large_file",
            "very_large_file",
            "function_dense",
            "class_dense",
            "import_heavy",
            "code_hotspot",
        }:
            return "review_structure"

        if finding_type in {
            "migration_issue",
            "migration_problem",
            "duplicate_migration",
            "migration_configuration",
        }:
            return "inspect_migration"

        return "inspect_source"

    def _determine_priority(
        self,
        findings: list[dict[str, Any]],
    ) -> str:

        if not findings:
            return "low"

        severities = {
            str(
                finding.get(
                    "severity",
                    "low",
                )
            ).lower()
            for finding in findings
        }

        if "critical" in severities:
            return "critical"

        if "high" in severities:
            return "high"

        if "medium" in severities:
            return "medium"

        return "low"

    def _build_warnings(
        self,
        context: dict[str, Any],
    ) -> list[str]:

        warnings: list[str] = []

        if not context.get(
            "entry_points"
        ):
            warnings.append(
                "No project entry point was detected."
            )

        if not context.get(
            "files"
        ):
            warnings.append(
                "No source-file details were returned."
            )

        warnings.append(
            "The plan is read-only and does not modify project files."
        )

        warnings.append(
            "Execution requires explicit user approval."
        )

        return warnings