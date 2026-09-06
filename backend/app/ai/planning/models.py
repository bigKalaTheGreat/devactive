from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PlanStep:
    order: int
    action: str
    target: str | None = None
    reason: str = ""
    priority: str = "medium"
    evidence: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": self.order,
            "action": self.action,
            "target": self.target,
            "reason": self.reason,
            "priority": self.priority,
            "evidence": self.evidence,
        }


@dataclass
class EngineeringPlan:
    project_root: str
    objective: str
    priority: str = "medium"
    steps: list[PlanStep] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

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
        }