from __future__ import annotations

from pathlib import Path

from .manifests import ManifestDiscovery


class EcosystemDetector:
    """
    Detects programming-language ecosystems from dependency manifests
    and source files.

    Manifest discovery is delegated to ManifestDiscovery so that
    dependency manifests can be located anywhere inside the repository.

    This class does not audit dependencies.
    It only determines which ecosystems are present.
    """

    IGNORED_DIRECTORIES = ManifestDiscovery.IGNORED_DIRECTORIES

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.manifest_discovery = ManifestDiscovery(self.root)

    def detect(self) -> set[str]:
        """
        Detect all ecosystems present in the repository.

        Ecosystems are detected primarily from dependency manifests.
        Python is additionally detected from Python source files so that
        Python projects without a dependency manifest are still recognized.
        """

        ecosystems = set(
            self.manifest_discovery.ecosystems()
        )

        if self._has_source_files("*.py"):
            ecosystems.add("python")

        return ecosystems

    def manifests(self):
        """
        Return all dependency manifests discovered in the repository.
        """

        return self.manifest_discovery.discover()

    def _has_source_files(
        self,
        pattern: str,
    ) -> bool:
        for path in self.root.rglob(pattern):
            if self._is_usable_path(path):
                return True

        return False

    def _is_usable_path(
        self,
        path: Path,
    ) -> bool:
        return not any(
            part in self.IGNORED_DIRECTORIES
            for part in path.parts
        )