from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class SyntaxLanguageValidator(ABC):
    """Language-specific syntax validation interface."""

    @property
    @abstractmethod
    def language(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def extensions(self) -> tuple[str, ...]:
        raise NotImplementedError

    @abstractmethod
    def validate(
        self,
        path: Path,
        source: str,
    ) -> dict[str, Any]:
        raise NotImplementedError