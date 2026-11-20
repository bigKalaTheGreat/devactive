from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from app.tools.executor import tool_executor

from .models import EngineeringPlan, MODIFICATION_TYPES, PlanStep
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
            if not isinstance(issue, dict):
                continue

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
            if not isinstance(signal, dict):
                continue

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
            if not isinstance(hotspot, dict):
                continue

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
            self._collect_dependency_findings(
                context
            )
        )

        findings.extend(
            self._collect_migration_findings(
                context
            )
        )
        findings.extend(
            self._collect_syntax_findings(
                context
            )
        )

        return findings

    def _collect_dependency_findings(
        self,
        context: dict[str, Any],
    ) -> list[dict[str, Any]]:

        dependency_summary = context.get(
            "dependency_summary"
        )

        if not isinstance(
            dependency_summary,
            dict,
        ):
            return []

        findings: list[dict[str, Any]] = []

        projects = dependency_summary.get(
            "projects"
        )

        results = dependency_summary.get(
            "results"
        )

        top_level_problems = dependency_summary.get(
            "problems"
        )

        # Prefer project-level results when available.
        # This preserves isolation in mixed projects.
        if isinstance(projects, list):
            for project in projects:
                if not isinstance(project, dict):
                    continue

                findings.extend(
                    self._dependency_findings_from_project(
                        project
                    )
                )

        # Some dependency-summary versions expose the
        # auditor's results directly instead of projects.
        if not findings and isinstance(results, list):
            for result in results:
                if not isinstance(result, dict):
                    continue

                findings.extend(
                    self._dependency_findings_from_project(
                        result
                    )
                )

        # Final fallback for summaries that expose only
        # the auditor's aggregated problems.
        if not findings and isinstance(
            top_level_problems,
            list,
        ):
            ecosystem = dependency_summary.get(
                "ecosystem"
            )

            for problem in top_level_problems:
                if not isinstance(problem, dict):
                    continue

                findings.append(
                    self._normalize_dependency_problem(
                        problem,
                        ecosystem=ecosystem,
                    )
                )

        return findings

    def _dependency_findings_from_project(
        self,
        project: dict[str, Any],
    ) -> list[dict[str, Any]]:

        problems = project.get(
            "problems",
            []
        )

        if not isinstance(
            problems,
            list,
        ):
            return []

        ecosystem = (
            project.get("ecosystem")
            or project.get("language")
            or project.get("type")
        )

        findings: list[dict[str, Any]] = []

        for problem in problems:
            if not isinstance(problem, dict):
                continue

            findings.append(
                self._normalize_dependency_problem(
                    problem,
                    ecosystem=ecosystem,
                )
            )

        return findings

    def _normalize_dependency_problem(
        self,
        problem: dict[str, Any],
        ecosystem: Any = None,
    ) -> dict[str, Any]:

        dependency = self._dependency_identifier(
            problem
        )

        file = (
            problem.get("file")
            or problem.get("path")
            or problem.get("file_path")
            or ""
        )

        message = problem.get(
            "message"
        )

        if not isinstance(
            message,
            str,
        ) or not message.strip():

            if dependency:
                message = (
                    "Dependency issue detected: "
                    f"{dependency}."
                )
            else:
                message = (
                    "Dependency issue detected."
                )

        finding: dict[str, Any] = {
            "type": "dependency_issue",
            "severity": "high",
            "file": file,
            "message": message,
            "dependency": dependency,
            "problem": problem,
        }

        if ecosystem:
            finding["ecosystem"] = ecosystem

        return finding

    def _dependency_identifier(
        self,
        problem: dict[str, Any],
    ) -> str:

        # Different ecosystems use different names:
        #
        # Go      -> module
        # Node    -> package
        # Rust    -> crate/dependency
        # .NET    -> namespace/package
        # PHP     -> namespace
        # Ruby    -> require
        # Elixir  -> require
        # Dart    -> package
        # Swift   -> import
        # C/C++   -> include
        #
        # The Planner intentionally normalizes these into
        # one generic "dependency" field.

        keys = (
            "module",
            "package",
            "crate",
            "dependency",
            "namespace",
            "require",
            "import",
            "include",
        )

        for key in keys:
            value = problem.get(key)

            if isinstance(
                value,
                str,
            ) and value.strip():
                return value.strip()

        distributions = problem.get(
            "distributions"
        )

        if isinstance(
            distributions,
            list,
        ):
            values = [
                str(value).strip()
                for value in distributions
                if str(value).strip()
            ]

            if values:
                return ", ".join(values)

        return ""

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

        if finding_type == "dependency_issue":
            return "inspect_dependency"

        if finding_type in {
            "migration_issue",
            "migration_problem",
            "duplicate_migration",
            "migration_configuration",
        }:
            return "inspect_migration"

        return "inspect_source"
    def _collect_syntax_findings(
        self,
        context: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """
        Create syntax-validation candidates for supported
        production source files.

        The planner does not perform validation. It only
        identifies files that the investigation engine should
        validate later.
        """

        files = context.get("files")

        if not isinstance(files, list):
            return []

        supported_languages = {
            "python",
            "javascript",
            "typescript",
            "go",
            "rust",
            "java",
            "kotlin",
        }

        findings: list[dict[str, Any]] = []

        for source_file in files:
            if not isinstance(source_file, dict):
                continue

            file_path = source_file.get("file")

            if not file_path:
                file_path = source_file.get("path")

            language = source_file.get("language")

            if not file_path or not language:
                continue

            normalized_language = str(language).strip().lower()

            if normalized_language not in supported_languages:
                continue

            if source_file.get("is_test", False):
                continue

            findings.append(
                {
                    "type": "syntax_issue",
                    "severity": "high",
                    "file": str(file_path),
                    "language": normalized_language,
                    "message": (
                        "Validate source syntax using the "
                        f"{normalized_language} validator."
                    ),
                }
            )

        return findings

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


# -------------------------------------------------------------------
# Repair-plan validation
# -------------------------------------------------------------------


class RepairPlanValidationError(ValueError):
    """Raised when a repair plan fails deterministic validation."""


class RepairPlanValidator:
    """Deterministic validation of repair plans against investigation
    evidence.

    The validator is independent of any AI provider: it checks that
    every proposed modification is traceable to a confirmed finding
    with valid evidence references, that target paths are confined to
    the project root, and that verification requirements are defined.
    AI-generated plans must never validate themselves.
    """

    def __init__(self, project_root: str):
        self.project_root = os.path.realpath(project_root)

    def validate(
        self,
        plan: EngineeringPlan,
        investigation_findings: list[dict[str, Any]],
    ) -> list[str]:
        """Return a list of validation error messages.

        An empty list means the plan passes all deterministic checks.
        Any non-empty list means the plan is blocked and must not be
        executed.
        """
        errors: list[str] = []

        # Build a lookup of confirmed findings keyed by target path.
        # Only CONFIRMED_BUG findings with non-empty evidence_ids can
        # support a repair modification.
        confirmed_by_path: dict[str, list[dict[str, Any]]] = {}
        for finding in investigation_findings:
            if not isinstance(finding, dict):
                continue
            if finding.get("classification") != "CONFIRMED_BUG":
                continue
            evidence_ids = finding.get("evidence_ids", [])
            if not isinstance(evidence_ids, list) or not evidence_ids:
                continue
            path = finding.get("path")
            if not isinstance(path, str) or not path.strip():
                continue
            confirmed_by_path.setdefault(path.strip(), []).append(finding)

        has_modifications = any(
            step.modification_type != "none" for step in plan.steps
        )

        for step in plan.steps:
            if step.modification_type == "none":
                continue

            step_errors = self._validate_modification_step(
                step, confirmed_by_path
            )
            errors.extend(step_errors)

        if has_modifications:
            if not plan.verification_requirements:
                errors.append(
                    "Plan contains modifications but no "
                    "plan-level verification requirements are defined."
                )
            if not plan.root_cause:
                errors.append(
                    "Plan contains modifications but no "
                    "plan-level root cause is identified."
                )
            if not plan.confirmed_problem:
                errors.append(
                    "Plan contains modifications but no "
                    "confirmed problem is identified."
                )

        return errors

    def _validate_modification_step(
        self,
        step: PlanStep,
        confirmed_by_path: dict[str, list[dict[str, Any]]],
    ) -> list[str]:
        errors: list[str] = []

        # Target path must be present and safe.
        if not step.target or not step.target.strip():
            errors.append(
                f"Step {step.order}: modification requires a target path."
            )
            return errors

        target = step.target.strip()

        if not self._is_safe_relative_path(target):
            errors.append(
                f"Step {step.order}: unsafe target path {target!r}: "
                "paths must be relative, contain no traversal "
                "segments, no absolute forms, and no drive letters."
            )
            return errors

        # Confinement: the resolved path must stay inside the project root.
        resolved = os.path.realpath(os.path.join(self.project_root, target))
        try:
            Path(resolved).relative_to(self.project_root)
        except ValueError:
            errors.append(
                f"Step {step.order}: target {target!r} resolves "
                "outside the authorized project root."
            )
            return errors

        # Every modification must be linked to a confirmed finding for
        # the same target path.
        finding_list = confirmed_by_path.get(target)
        if not finding_list:
            errors.append(
                f"Step {step.order}: no confirmed finding for target "
                f"{target}; modifications require a CONFIRMED_BUG "
                "finding with supporting evidence."
            )
            return errors

        # Evidence references in the step must resolve to evidence_ids
        # from a confirmed finding for this target.
        if not step.evidence:
            errors.append(
                f"Step {step.order}: no evidence references for "
                f"{target}; modifications require supporting evidence."
            )
        for ref in step.evidence:
            if not isinstance(ref, str) or not ref.strip():
                errors.append(
                    f"Step {step.order}: invalid evidence reference "
                    f"{ref!r}."
                )
                continue
            if not any(
                ref in f.get("evidence_ids", []) for f in finding_list
            ):
                errors.append(
                    f"Step {step.order}: evidence reference {ref!r} "
                    f"is not supported by any confirmed finding for "
                    f"{target}."
                )

        # Root cause must be identified.
        if not step.root_cause or not step.root_cause.strip():
            errors.append(
                f"Step {step.order}: no root cause identified for "
                f"{target}."
            )

        # Verification requirements must be defined per step.
        if not step.verification_requirements:
            errors.append(
                f"Step {step.order}: no verification requirements "
                f"defined for {target}."
            )

        return errors

    @staticmethod
    def _is_safe_relative_path(path: str) -> bool:
        """Return True if ``path`` is a lexically safe relative path."""
        if "\x00" in path:
            return False
        if re.match(r"^[A-Za-z]:", path):
            return False
        normalized = path.replace("\\", "/")
        if normalized.startswith("/"):
            return False
        if any(part == ".." for part in normalized.split("/")):
            return False
        return True


# -------------------------------------------------------------------
# Repair-plan generation
# -------------------------------------------------------------------


class EngineeringPlannerRepairMixin:
    """Mixin providing evidence-grounded repair-plan generation.

    This extends EngineeringPlanner without replacing it. The existing
    ``plan() method continues to produce inspection-only plans.
    ``plan_repair()`` produces modification plans grounded in
    investigation findings.
    """

    def plan_repair(
        self,
        investigation_findings: list[dict[str, Any]],
        objective: str = "Repair confirmed defects",
    ) -> EngineeringPlan:
        """Build an evidence-grounded repair plan from investigation
        findings.

        Only CONFIRMED_BUG findings with non-empty evidence references
        and a target path produce repair steps. Unconfirmed findings,
        missing evidence, ambiguous root causes, and unsupported target
        files are excluded. The resulting plan must pass
        ``RepairPlanValidator`` validation before it can be considered
        eligible for execution.

        This method does not modify any files and does not authorize
        execution.
        """
        confirmed_findings: list[dict[str, Any]] = []
        for finding in investigation_findings:
            if not isinstance(finding, dict):
                continue
            if finding.get("classification") != "CONFIRMED_BUG":
                continue
            evidence_ids = finding.get("evidence_ids", [])
            if not isinstance(evidence_ids, list) or not evidence_ids:
                continue
            path = finding.get("path")
            if not isinstance(path, str) or not path.strip():
                continue
            confirmed_findings.append(finding)

        # Stable unique identity for this plan.
        plan_id = uuid.uuid4().hex

        steps: list[PlanStep] = []
        for index, finding in enumerate(confirmed_findings, start=1):
            target = str(finding.get("path", "")).strip()
            evidence_ids = list(finding.get("evidence_ids", []))
            message = str(finding.get("message", "")).strip()

            step_fingerprint = _compute_step_fingerprint(
                plan_id,
                PlanStep(
                    order=index,
                    action="write",
                    target=target,
                    reason=(
                        f"Repair confirmed bug: {message}"
                        if message
                        else f"Repair confirmed bug in {target}"
                    ),
                    priority=finding.get("severity", "medium"),
                    evidence=evidence_ids,
                    modification_type="write",
                    proposed_content=None,
                    root_cause=message,
                    verification_requirements=[
                        f"Verify {target} resolves the confirmed issue.",
                        f"Run tests covering {target}.",
                    ],
                    risks=[
                        "Modification may introduce regressions.",
                    ],
                    dependencies=[],
                ),
            )

            steps.append(
                PlanStep(
                    order=index,
                    action="write",
                    target=target,
                    reason=(
                        f"Repair confirmed bug: {message}"
                        if message
                        else f"Repair confirmed bug in {target}"
                    ),
                    priority=finding.get("severity", "medium"),
                    evidence=evidence_ids,
                    modification_type="write",
                    proposed_content=None,
                    root_cause=message,
                    verification_requirements=[
                        f"Verify {target} resolves the confirmed issue.",
                        f"Run tests covering {target}.",
                    ],
                    risks=[
                        "Modification may introduce regressions.",
                    ],
                    dependencies=[],
                    plan_id=plan_id,
                    step_fingerprint=step_fingerprint,
                )
            )

        root_causes = [
            str(f.get("message", "")).strip()
            for f in confirmed_findings
            if f.get("message")
        ]
        plan_root_cause = "; ".join(root_causes) if root_causes else None

        has_steps = len(steps) > 0

        plan_fingerprint = _compute_plan_fingerprint(plan_id, steps)

        return EngineeringPlan(
            project_root=str(self.root),
            objective=objective,
            priority="high" if confirmed_findings else "low",
            steps=steps,
            confirmed_problem=(
                "Confirmed bug(s) identified during investigation."
                if confirmed_findings
                else None
            ),
            root_cause=plan_root_cause,
            verification_requirements=(
                [
                    "All modified files pass syntax validation.",
                    "All modified files pass project tests.",
                    "No regressions in related functionality.",
                ]
                if has_steps
                else []
            ),
            requires_human_approval=has_steps,
            plan_id=plan_id,
            warnings=[
                "Repair plan is evidence-grounded and does not "
                "modify files directly.",
                "Plan requires human approval before execution.",
                "Plan must pass deterministic validation before "
                "execution.",
            ],
        )


# Attach the repair mixin methods to EngineeringPlanner.
EngineeringPlanner.plan_repair = EngineeringPlannerRepairMixin.plan_repair  # type: ignore[attr-defined]


# -------------------------------------------------------------------
# Repair plan identity and fingerprint helpers
# -------------------------------------------------------------------


def _compute_plan_fingerprint(
    plan_id: str,
    steps: list[PlanStep],
) -> str:
    """Compute a deterministic integrity fingerprint for a plan's
    modification steps.

    The fingerprint covers: plan_id, step order, target,
    modification_type, evidence references, root cause, source
    content hash, and proposed content hash. Any change to these
    fields invalidates the fingerprint, which lets the validator
    detect plans that were tampered with after content generation.
    """
    parts: list[str] = [plan_id]
    for step in steps:
        if step.modification_type == "none":
            continue
        parts.append(
            "|".join(
                [
                    str(step.order),
                    step.target or "",
                    step.modification_type,
                    "|".join(sorted(step.evidence)),
                    step.root_cause or "",
                    step.source_content_hash or "",
                    step.proposed_content or "",
                ]
            )
        )
    return hashlib.sha256("||".join(parts).encode("utf-8")).hexdigest()


def _compute_step_fingerprint(
    plan_id: str,
    step: PlanStep,
) -> str:
    """Compute a deterministic fingerprint for a single step."""
    return hashlib.sha256(
        "||".join(
            [
                plan_id,
                str(step.order),
                step.target or "",
                step.modification_type,
                "|".join(sorted(step.evidence)),
                step.root_cause or "",
                step.source_content_hash or "",
                step.proposed_content or "",
            ]
        ).encode("utf-8")
    ).hexdigest()


# -------------------------------------------------------------------
# Repair content generation
# -------------------------------------------------------------------


class RepairContentValidationError(ValueError):
    """Raised when generated repair content fails deterministic
    validation."""


class RepairContentValidator:
    """Deterministic validation of AI-generated repair content.

    Ensures generated content is properly bound to:
    - A valid originating plan (via plan_id and step fingerprint)
    - A confirmed finding
    - Supporting evidence references that resolve to collected evidence
    - An authorized target file within the project root
    - The plan's authorized scope (no unrelated changes)

    AI-generated content must never become evidence or authorize its
    own execution. This validator is provider-independent and
    deterministic.

    The validator checks structural and binding properties only. It
    does not assess semantic correctness of generated code or detect
    malicious code patterns.
    """

    # Maximum generated content size per step (bytes).
    MAX_CONTENT_BYTES = 100_000

    def __init__(self, project_root: str):
        self.project_root = os.path.realpath(project_root)

    def validate(
        self,
        plan: EngineeringPlan,
        investigation_findings: list[dict[str, Any]],
        evidence_items: list[dict[str, Any]],
    ) -> list[str]:
        """Return a list of validation error messages.

        An empty list means the generated content passes all
        deterministic checks. Any non-empty list means the content
        is blocked and must not be executed.
        """
        errors: list[str] = []

        # Build lookups
        confirmed_by_path: dict[str, list[dict[str, Any]]] = {}
        for finding in investigation_findings:
            if not isinstance(finding, dict):
                continue
            if finding.get("classification") != "CONFIRMED_BUG":
                continue
            path = finding.get("path")
            if isinstance(path, str) and path.strip():
                confirmed_by_path.setdefault(path.strip(), []).append(finding)

        evidence_by_id: dict[str, dict[str, Any]] = {}
        for ev in evidence_items:
            if not isinstance(ev, dict):
                continue
            eid = ev.get("id")
            if eid is not None:
                evidence_by_id[str(eid)] = ev

        # Authorized targets from the plan (scope boundary)
        authorized_targets: set[str] = set()
        for step in plan.steps:
            if step.modification_type != "none" and step.target:
                authorized_targets.add(step.target.strip())

        # Validate plan identity fingerprint for modification steps.
        for step in plan.steps:
            if step.modification_type == "none":
                continue
            if step.plan_id and step.plan_id != (plan.plan_id or ""):
                errors.append(
                    f"Step {step.order}: plan_id {step.plan_id!r} does "
                    f"not match originating plan {plan.plan_id!r}."
                )
                continue
            expected_fingerprint = _compute_step_fingerprint(
                plan.plan_id or "", step
            )
            if (
                step.step_fingerprint is not None
                and step.step_fingerprint != expected_fingerprint
            ):
                errors.append(
                    f"Step {step.order}: step fingerprint does not "
                    "match expected value; plan scope, target, "
                    "evidence, or modification type may have changed "
                    "after content generation."
                )

        for step in plan.steps:
            if step.modification_type == "none":
                continue

            step_errors = self._validate_generated_step(
                step,
                confirmed_by_path,
                evidence_by_id,
                authorized_targets,
            )
            errors.extend(step_errors)

        return errors

    def _validate_generated_step(
        self,
        step: PlanStep,
        confirmed_by_path: dict[str, list[dict[str, Any]]],
        evidence_by_id: dict[str, dict[str, Any]],
        authorized_targets: set[str],
    ) -> list[str]:
        errors: list[str] = []

        target = (step.target or "").strip()
        if not target:
            errors.append(
                f"Step {step.order}: modification requires a target path."
            )
            return errors

        # Path safety (lexical)
        if not self._is_safe_relative_path(target):
            errors.append(
                f"Step {step.order}: unsafe target path {target!r}: "
                "paths must be relative, contain no traversal "
                "segments, no absolute forms, and no drive letters."
            )
            return errors

        # Confinement: resolved path must stay inside project root
        resolved = os.path.realpath(os.path.join(self.project_root, target))
        try:
            Path(resolved).relative_to(self.project_root)
        except ValueError:
            errors.append(
                f"Step {step.order}: target {target!r} resolves "
                "outside the authorized project root."
            )
            return errors

        # Target must be within the plan's authorized scope
        if target not in authorized_targets:
            errors.append(
                f"Step {step.order}: target {target!r} exceeds the "
                "plan's authorized scope."
            )
            return errors

        # Must be linked to a confirmed finding for this target
        finding_list = confirmed_by_path.get(target)
        if not finding_list:
            errors.append(
                f"Step {step.order}: no confirmed finding for target "
                f"{target}; generated content requires a CONFIRMED_BUG "
                "finding with supporting evidence."
            )
            return errors

        # Modification type must be a permitted write-like action.
        if step.modification_type not in ("write", "replace"):
            errors.append(
                f"Step {step.order}: modification type "
                f"{step.modification_type!r} is not supported for "
                "generated repair content."
            )
            return errors

        # Must have generated content
        if not step.proposed_content or not step.proposed_content.strip():
            errors.append(
                f"Step {step.order}: no generated content for "
                f"modification of {target}."
            )
            return errors

        # Content size limit
        content_bytes = len(step.proposed_content.encode("utf-8"))
        if content_bytes > self.MAX_CONTENT_BYTES:
            errors.append(
                f"Step {step.order}: generated content size "
                f"{content_bytes} bytes exceeds limit of "
                f"{self.MAX_CONTENT_BYTES} bytes."
            )
            return errors

        # Evidence references must resolve to collected evidence
        if not step.evidence:
            errors.append(
                f"Step {step.order}: no evidence references for "
                f"{target}; generated content requires evidence."
            )
        for ref in step.evidence:
            if not isinstance(ref, str) or not ref.strip():
                errors.append(
                    f"Step {step.order}: invalid evidence reference "
                    f"{ref!r}."
                )
                continue
            if ref not in evidence_by_id:
                errors.append(
                    f"Step {step.order}: evidence reference {ref!r} "
                    "does not resolve to collected evidence."
                )
                continue
            # Evidence must belong to a confirmed finding for this target
            if not any(
                ref in f.get("evidence_ids", []) for f in finding_list
            ):
                errors.append(
                    f"Step {step.order}: evidence reference {ref!r} "
                    "is not supported by any confirmed finding for "
                    f"{target}."
                )

        # Root cause must be identified
        if not step.root_cause or not step.root_cause.strip():
            errors.append(
                f"Step {step.order}: no root cause identified for "
                f"{target}."
            )

        # Source content hash must be present for replacement steps.
        # This ensures the generator read the current file before
        # producing replacement content. Source freshness (the file
        # being unchanged since generation) is NOT enforced here; it
        # must be re-checked against the disk before any repair
        # execution occurs.
        if step.modification_type == "replace":
            if step.source_content_hash is None:
                errors.append(
                    f"Step {step.order}: source_content_hash is missing "
                    f"for {target}; replacement content was generated "
                    f"without reading the current file."
                )

        return errors

    @staticmethod
    def _is_safe_relative_path(path: str) -> bool:
        """Return True if ``path`` is a lexically safe relative path."""
        if "\x00" in path:
            return False
        if re.match(r"^[A-Za-z]:", path):
            return False
        normalized = path.replace("\\", "/")
        if normalized.startswith("/"):
            return False
        if any(part == ".." for part in normalized.split("/")):
            return False
        return True


class RepairContentGenerator:
    """Generates proposed repair content from validated repair plans
    using the existing AI provider abstraction.

    This class prepares content only. It does not modify files,
    execute code, or authorize repairs. Generated content is bound to
    the originating plan, confirmed finding, evidence references, and
    target file.

    Before generating content, the generator reads the current target
    file (within the authorized project root) and includes its
    contents in the provider prompt, so the AI can produce a
    meaningful replacement rather than inferring the file structure
    from possibly-truncated evidence excerpts.
    """

    def __init__(self, ai_service: Any, project_root: str):
        self.ai_service = ai_service
        self.project_root = project_root

    async def generate_content(
        self,
        plan: EngineeringPlan,
        investigation_findings: list[dict[str, Any]],
        evidence_items: list[dict[str, Any]],
    ) -> EngineeringPlan:
        """Generate proposed content for each modification step.

        Returns a new EngineeringPlan with ``proposed_content``
        populated for modification steps. Original plan fields and
        investigation history are preserved; nothing is silently
        replaced or mutated.

        Deterministic validation is enforced internally: if any
        generated step fails validation, ``RepairContentValidationError``
        is raised and no content is returned.

        Does not modify files or execute repairs.
        """
        # Build evidence lookup by ID
        evidence_by_id: dict[str, dict[str, Any]] = {}
        for ev in evidence_items:
            if isinstance(ev, dict) and ev.get("id") is not None:
                evidence_by_id[str(ev["id"])] = ev

        # Build confirmed findings lookup by path
        confirmed_by_path: dict[str, list[dict[str, Any]]] = {}
        for finding in investigation_findings:
            if not isinstance(finding, dict):
                continue
            if finding.get("classification") != "CONFIRMED_BUG":
                continue
            path = finding.get("path")
            if isinstance(path, str) and path.strip():
                confirmed_by_path.setdefault(path.strip(), []).append(finding)

        new_steps: list[PlanStep] = []
        for step in plan.steps:
            if step.modification_type == "none":
                new_steps.append(step)
                continue

            target = (step.target or "").strip()

            # Read current target file content (bounded, confined to
            # project root) to provide actual source context to the
            # provider instead of relying solely on truncated evidence
            # excerpts.
            source_content, source_hash, read_status = (
                await self._read_target_file(target)
            )

            # Enforce read-before-generate: replacement of an existing
            # file requires a successful read. A genuinely new file
            # (write on a non-existent target) is permitted without
            # source content.
            if step.modification_type == "replace":
                if read_status != "ok":
                    raise RepairContentValidationError(
                        f"Cannot replace {target}: target file could "
                        f"not be read (status: {read_status}). "
                        f"Replacement requires an existing, readable "
                        f"source file."
                    )
            elif step.modification_type == "write":
                if read_status == "error":
                    raise RepairContentValidationError(
                        f"Cannot write {target}: target file could "
                        f"not be read (status: {read_status})."
                    )
                # read_status == "not_found" is expected for new file
                # creation; source_content will be None.

            finding_list = confirmed_by_path.get(target, [])

            # Gather evidence excerpts for this target
            evidence_excerpts: list[str] = []
            for ref in step.evidence:
                ev = evidence_by_id.get(ref)
                if ev and isinstance(ev.get("excerpt"), str):
                    evidence_excerpts.append(ev["excerpt"])

            root_cause = step.root_cause or ""
            message = finding_list[0].get("message", "") if finding_list else ""

            generated = await self._generate_step_content(
                target=target,
                modification_type=step.modification_type,
                root_cause=root_cause,
                message=message,
                evidence_excerpts=evidence_excerpts,
                evidence_ids=list(step.evidence),
                source_content=source_content,
                source_hash=source_hash,
            )

            new_step = PlanStep(
                order=step.order,
                action=step.action,
                target=step.target,
                reason=step.reason,
                priority=step.priority,
                evidence=list(step.evidence),
                modification_type=step.modification_type,
                proposed_content=generated.get("content", step.proposed_content),
                root_cause=step.root_cause,
                verification_requirements=list(step.verification_requirements),
                risks=list(step.risks),
                dependencies=list(step.dependencies),
                plan_id=step.plan_id or (plan.plan_id or ""),
                step_fingerprint=_compute_step_fingerprint(
                    step.plan_id or (plan.plan_id or ""),
                    PlanStep(
                        order=step.order,
                        action=step.action,
                        target=step.target,
                        reason=step.reason,
                        priority=step.priority,
                        evidence=list(step.evidence),
                        modification_type=step.modification_type,
                        proposed_content=generated.get("content", step.proposed_content),
                        root_cause=step.root_cause,
                        verification_requirements=list(step.verification_requirements),
                        risks=list(step.risks),
                        dependencies=list(step.dependencies),
                        source_content=source_content,
                        source_content_hash=source_hash,
                    ),
                ),
                source_content=source_content,
                source_content_hash=source_hash,
            )
            new_steps.append(new_step)

        result_plan = EngineeringPlan(
            project_root=plan.project_root,
            objective=plan.objective,
            priority=plan.priority,
            steps=new_steps,
            warnings=list(plan.warnings),
            confirmed_problem=plan.confirmed_problem,
            root_cause=plan.root_cause,
            verification_requirements=list(plan.verification_requirements),
            requires_human_approval=plan.requires_human_approval,
            plan_id=plan.plan_id,
        )

        # Enforce deterministic validation internally: generated
        # content cannot be returned as successful without passing
        # validation.
        validator = RepairContentValidator(self.project_root)
        validation_errors = validator.validate(
            result_plan, investigation_findings, evidence_items
        )
        if validation_errors:
            raise RepairContentValidationError(
                "Generated repair content failed validation: "
                + "; ".join(validation_errors)
            )

        return result_plan

    async def _read_target_file(
        self,
        target: str,
    ) -> tuple[str | None, str | None, str]:
        """Read the current content of a target file within the
        authorized project root.

        Uses the existing project_read tool through ToolExecutor so
        that path confinement, file size limits, and binary rejection
        are all enforced by the existing tool layer.

        Returns a tuple of (content, sha256_hash, status) where status
        is one of:
          - "ok": file was successfully read
          - "not_found": target does not exist (valid for new file
            creation with "write" modification type)
          - "error": file exists but could not be read (permission
            denied, binary file, oversized, tool error, etc.)

        Does not modify files or execute repairs.
        """
        # Lexical path safety check before any filesystem access.
        if not RepairContentValidator._is_safe_relative_path(target):
            return None, None, "error"

        # Confinement check: resolved path must stay inside project root.
        resolved = os.path.realpath(os.path.join(self.project_root, target))
        try:
            Path(resolved).relative_to(self.project_root)
        except ValueError:
            return None, None, "error"

        # Check if the file exists before attempting to read.
        if not os.path.exists(resolved):
            return None, None, "not_found"

        try:
            result = await tool_executor.execute(
                "project_read",
                path=target,
                root=self.project_root,
                start_line=1,
                max_lines=500,
            )
        except Exception:
            # Tool execution failure (tool not registered, etc.).
            return None, None, "error"

        if not result.success or not result.data:
            return None, None, "error"

        data = result.data
        content_lines = data.get("lines", [])
        content = "\n".join(
            str(line.get("content", "")) for line in content_lines
        )
        content_hash = hashlib.sha256(
            content.encode("utf-8")
        ).hexdigest()
        return content, content_hash, "ok"

    async def _generate_step_content(
        self,
        target: str,
        modification_type: str,
        root_cause: str,
        message: str,
        evidence_excerpts: list[str],
        evidence_ids: list[str],
        source_content: str | None = None,
        source_hash: str | None = None,
    ) -> dict[str, Any]:
        """Generate proposed file content using the AI provider.

        Returns a dict with keys: path, action, content, reason,
        evidence_ids. On provider failure or malformed response,
        returns empty content so validation can reject it.
        """
        evidence_text = "\n".join(
            f"--- Evidence {i+1} ---\n{excerpt}"
            for i, excerpt in enumerate(evidence_excerpts)
        ) or "No evidence excerpts available."

        source_section = ""
        if source_content is not None:
            source_section = f"""
CURRENT FILE CONTENT ({target}):
{source_content}
"""

        prompt = f"""
You are DevActive, an autonomous software engineering agent.

TASK: Generate proposed code changes to fix a confirmed bug.

You are proposing changes only. You do NOT have permission to modify
files, execute code, or install dependencies. Your output will be
reviewed by a human before any action is taken.

TARGET FILE: {target}
MODIFICATION TYPE: {modification_type}
CONFIRMED BUG: {message}
ROOT CAUSE: {root_cause}
SUPPORTING EVIDENCE IDS: {', '.join(evidence_ids)}
{source_section}
EVIDENCE EXCERPTS (collected by the CLI, may be truncated or redacted):
{evidence_text}

INSTRUCTIONS:
1. Analyze the root cause and evidence to determine the minimal fix.
2. Produce the COMPLETE new file content for {target}.
3. Make the smallest change necessary to fix the confirmed bug.
4. Do not invent files, functions, or dependencies not supported by
   evidence.
5. Do not make unrelated changes.
6. Preserve existing functionality and coding style.
7. Return ONLY valid JSON with keys: "path", "action", "content",
   "reason", "evidence_ids".
8. Do not include markdown or text outside JSON.

Return ONLY a valid JSON object.
"""

        try:
            raw_response = await self.ai_service.provider.generate(prompt)
        except Exception as exc:
            # Provider failure: return empty content so validation
            # rejects it rather than fabricating a fix.
            return {
                "path": target,
                "action": modification_type,
                "content": "",
                "reason": f"Provider generation failed: {exc}",
                "evidence_ids": list(evidence_ids),
            }

        # Parse JSON response
        try:
            text = raw_response.strip()
            if text.startswith("```"):
                text = re.sub(
                    r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE
                )
                text = re.sub(r"\s*```$", "", text, flags=re.IGNORECASE)
                text = text.strip()
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            # Malformed response: return empty content
            return {
                "path": target,
                "action": modification_type,
                "content": "",
                "reason": "Provider returned malformed JSON.",
                "evidence_ids": list(evidence_ids),
            }

        return {
            "path": data.get("path", target),
            "action": data.get("action", modification_type),
            "content": data.get("content", ""),
            "reason": data.get("reason", ""),
            "evidence_ids": data.get("evidence_ids", list(evidence_ids)),
        }


# -------------------------------------------------------------------
# EngineeringPlanner content generation method
# -------------------------------------------------------------------


async def _generate_repair_content(
    self,
    ai_service: Any,
    plan: EngineeringPlan,
    investigation_findings: list[dict[str, Any]],
    evidence_items: list[dict[str, Any]],
) -> EngineeringPlan:
    """Generate proposed repair content for a validated plan using
    the existing AI provider abstraction.

    This method prepares content only. It does not modify files or
    execute repairs. Generated content is bound to the plan, confirmed
    findings, evidence references, and target files.

    Args:
        ai_service: Configured AIService instance (provider used for
            generation).
        plan: A validated EngineeringPlan from plan_repair().
        investigation_findings: Investigation findings used to create
            the plan.
        evidence_items: Collected evidence items with excerpts.

    Returns:
        A new EngineeringPlan with proposed_content populated for
        modification steps.

    Raises:
        RepairContentValidationError: If generated content fails
            deterministic validation.
    """
    generator = RepairContentGenerator(ai_service, str(self.root))
    return await generator.generate_content(
        plan, investigation_findings, evidence_items
    )


# Attach generate_repair_content to EngineeringPlanner.
EngineeringPlanner.generate_repair_content = _generate_repair_content  # type: ignore[attr-defined]