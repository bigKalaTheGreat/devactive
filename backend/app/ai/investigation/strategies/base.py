from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from app.ai.investigation.models import InvestigationResult


class InvestigationStrategy(ABC):
    """
    Base interface for evidence-based investigation strategies.

    Strategies are read-only.

    They must not:
        - modify files
        - execute shell commands
        - install dependencies
        - create branches
        - commit changes
        - push changes
        - create pull requests
    """

    @property
    @abstractmethod
    def finding_types(self) -> tuple[str, ...]:
        raise NotImplementedError

    def supports(
        self,
        finding: dict[str, Any],
    ) -> bool:
        return finding.get("type") in self.finding_types

    @abstractmethod
    async def investigate(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:
        raise NotImplementedError