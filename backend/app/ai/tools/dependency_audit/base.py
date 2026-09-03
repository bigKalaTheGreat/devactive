from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Sequence

from .manifests import Manifest


class DependencyAuditorBase(ABC):
    """
    Base interface for ecosystem-specific dependency auditors.

    Each ecosystem implementation receives the manifests discovered
    by the generic ManifestDiscovery layer.

    Each implementation is responsible for:
        - reading its provided manifests
        - discovering dependencies used by source code
        - discovering declared dependencies
        - comparing the two
        - returning a normalized audit result

    This class is language-agnostic.
    """

    ecosystem: str = "unknown"

    def __init__(
        self,
        root: str | Path,
        manifests: Sequence[Manifest] | None = None,
    ):
        self.root = Path(root).resolve()

        self.manifests = list(
            manifests or []
        )

    @abstractmethod
    def audit(self) -> dict[str, Any]:
        """
        Run the dependency audit for this ecosystem.
        """
        raise NotImplementedError

    def result(
        self,
        *,
        status: str,
        success: bool,
        summary: str,
        problems: list[dict[str, Any]] | None = None,
        **data: Any,
    ) -> dict[str, Any]:
        """
        Build a normalized ecosystem audit result.
        """

        return {
            "ecosystem": self.ecosystem,
            "status": status,
            "success": success,
            "summary": summary,
            "problems": problems or [],
            **data,
        }

    def manifest_paths(self) -> list[Path]:
        """
        Return the paths of manifests assigned to this auditor.
        """

        return [
            manifest.path
            for manifest in self.manifests
        ]

    def manifest_names(self) -> list[str]:
        """
        Return the filenames of manifests assigned to this auditor.
        """

        return [
            manifest.name
            for manifest in self.manifests
        ]