from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# Modification types for repair-plan steps.
# "none" means the step is an inspection (read-only) step, preserving
# backward compatibility with the existing planner output.
# "write" | "replace" | "delete" are modification actions that require
# evidence grounding and deterministic validation before execution.
MODIFICATION_TYPES = frozenset({"none", "write", "replace", "delete"})


@dataclass
class PlanStep:
    order: int
    action: str
    target: str | None = None
    reason: str = ""
    priority: str = "medium"
    evidence: list[str] = field(default_factory=list)
    # Repair-plan fields (optional; default preserves inspection-mode behavior).
    modification_type: str = "none"
    proposed_content: str | None = None
    root_cause: str | None = None
    verification_requirements: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    # Plan identity binding: links this step to its originating plan
    # and captures an integrity fingerprint for tamper detection.
    plan_id: str | None = None
    step_fingerprint: str | None = None
    # Source context captured before generation (for reference only,
    # not used to validate generated content correctness).
    source_content: str | None = None
    source_content_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": self.order,
            "action": self.action,
            "target": self.target,
            "reason": self.reason,
            "priority": self.priority,
            "evidence": self.evidence,
            "modification_type": self.modification_type,
            "proposed_content": self.proposed_content,
            "root_cause": self.root_cause,
            "verification_requirements": self.verification_requirements,
            "risks": self.risks,
            "dependencies": self.dependencies,
            "plan_id": self.plan_id,
            "step_fingerprint": self.step_fingerprint,
            "source_content": self.source_content,
            "source_content_hash": self.source_content_hash,
        }


@dataclass
class EngineeringPlan:
    project_root: str
    objective: str
    priority: str = "medium"
    steps: list[PlanStep] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Repair-plan fields (optional; default preserves inspection-mode behavior).
    confirmed_problem: str | None = None
    root_cause: str | None = None
    verification_requirements: list[str] = field(default_factory=list)
    requires_human_approval: bool = True
    # Stable unique identity for this plan, assigned at creation time.
    plan_id: str | None = None

    @property
    def step_count(self) -> int:
        return len(self.steps)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_root": self.project_root,
            "objective": self.objective,
            "priority": self.priority,
            "step_count": self.step_count,
            "steps": [
                step.to_dict()
                for step in self.steps
            ],
            "warnings": self.warnings,
            "confirmed_problem": self.confirmed_problem,
            "root_cause": self.root_cause,
            "verification_requirements": self.verification_requirements,
            "requires_human_approval": self.requires_human_approval,
            "plan_id": self.plan_id,
        }