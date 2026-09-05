from __future__ import annotations

from pathlib import Path
from typing import Any

from .detector import EcosystemDetector
from .dotnet import DotNetDependencyAuditor
from .rust import RustDependencyAuditor
from .php import PHPDependencyAuditor
from .node import NodeDependencyAuditor
from .jvm import JVMDependencyAuditor
from .manifests import Manifest
from .go import GoDependencyAuditor
from .python import PythonDependencyAuditor
from .ruby import RubyDependencyAuditor
from .elixir import ElixirDependencyAuditor
from .dart import DartDependencyAuditor
from .swift import SwiftDependencyAuditor
from .cpp import CPPDependencyAuditor


class DependencyAuditor:
    """
    Project-wide dependency audit orchestrator.

    This class is language-agnostic.

    It:
        1. Discovers dependency manifests across the repository.
        2. Detects all ecosystems.
        3. Groups manifests by ecosystem.
        4. Delegates each ecosystem to its appropriate auditor.
        5. Combines all ecosystem results into one report.

    This class does not parse dependencies itself.
    """

    AUDITORS = {
        "python": PythonDependencyAuditor,
        "node": NodeDependencyAuditor,
        "go": GoDependencyAuditor,
        "rust": RustDependencyAuditor,
        "jvm": JVMDependencyAuditor,
        "dotnet": DotNetDependencyAuditor,
        "php": PHPDependencyAuditor,
        "ruby": RubyDependencyAuditor,
        "elixir": ElixirDependencyAuditor,
        "dart": DartDependencyAuditor,
        "swift": SwiftDependencyAuditor,
        "cpp": CPPDependencyAuditor,
    }

    def __init__(
        self,
        root: str | Path,
    ):
        self.root = Path(root).resolve()

        self.detector = EcosystemDetector(
            self.root
        )

    def audit(self) -> dict[str, Any]:
        """
        Run a complete project-wide dependency audit.
        """

        manifests = self.detector.manifests()

        ecosystems = {
            manifest.ecosystem
            for manifest in manifests
        }

        # Python projects can exist without a dependency manifest.
        # Detect Python source files through the ecosystem detector.
        detected_ecosystems = self.detector.detect()

        ecosystems.update(
            detected_ecosystems
        )

        if not ecosystems:
            return {
                "status": "SKIPPED",
                "success": True,
                "ecosystems": [],
                "summary": (
                    "No supported or recognizable "
                    "dependency ecosystem was detected."
                ),
                "manifests": [],
                "results": [],
                "problems": [],
            }

        manifests_by_ecosystem: dict[
            str,
            list[Manifest],
        ] = {}

        for manifest in manifests:
            manifests_by_ecosystem.setdefault(
                manifest.ecosystem,
                [],
            ).append(manifest)

        results: list[dict[str, Any]] = []

        for ecosystem in sorted(ecosystems):
            auditor_class = self.AUDITORS.get(
                ecosystem
            )

            if auditor_class is None:
                results.append(
                    {
                        "ecosystem": ecosystem,
                        "status": "SKIPPED",
                        "success": True,
                        "summary": (
                            f"{ecosystem.title()} dependency "
                            "auditing is detected but not "
                            "implemented yet."
                        ),
                        "manifests": [
                            str(manifest.path)
                            for manifest in manifests_by_ecosystem.get(
                                ecosystem,
                                [],
                            )
                        ],
                        "problems": [],
                    }
                )

                continue

            ecosystem_manifests = (
                manifests_by_ecosystem.get(
                    ecosystem,
                    [],
                )
            )

            try:
                auditor = self._create_auditor(
                    auditor_class,
                    ecosystem_manifests,
                )

                results.append(
                    auditor.audit()
                )

            except Exception as exc:
                results.append(
                    {
                        "ecosystem": ecosystem,
                        "status": "ERROR",
                        "success": False,
                        "summary": (
                            f"{ecosystem.title()} dependency "
                            "audit failed."
                        ),
                        "manifests": [
                            str(manifest.path)
                            for manifest in ecosystem_manifests
                        ],
                        "problems": [
                            {
                                "type": "audit_error",
                                "message": str(exc),
                            }
                        ],
                    }
                )

        problems: list[dict[str, Any]] = []

        for result in results:
            problems.extend(
                result.get(
                    "problems",
                    [],
                )
            )
        projects: list[dict[str, Any]] = []

        for result in results:
            projects.extend(
                result.get(
                    "projects",
                    [],
                )
            )

        has_errors = any(
            result.get("status") == "ERROR"
            for result in results
        )

        has_issues = bool(problems)

        if has_errors:
            status = "ERROR"
            success = False

        elif has_issues:
            status = "ISSUES_FOUND"
            success = False

        else:
            status = "PASS"
            success = True

        ecosystem_names = ", ".join(
            sorted(ecosystems)
        )

        if status == "PASS":
            summary = (
                "Dependency audit completed successfully "
                f"for: {ecosystem_names}."
            )

        elif status == "ISSUES_FOUND":
            summary = (
                "Dependency audit found "
                f"{len(problems)} potential issue(s) "
                f"across: {ecosystem_names}."
            )

        else:
            summary = (
                "Dependency audit encountered an error."
            )

        return {
            "status": status,
            "success": success,
            "ecosystems": sorted(ecosystems),
            "summary": summary,
            "manifests": [
                {
                    "ecosystem": manifest.ecosystem,
                    "name": manifest.name,
                    "path": str(manifest.path),
                }
                for manifest in manifests
            ],
            "projects": projects,
            "results": results,
            "problems": problems,
        }

    def _create_auditor(
        self,
        auditor_class: type,
        manifests: list[Manifest],
    ):
        """
        Create an ecosystem auditor.

        New ecosystem auditors should accept:

            root
            manifests

        This keeps the orchestrator generic while allowing
        each ecosystem to interpret its own manifests.
        """

        return auditor_class(
            self.root,
            manifests=manifests,
        )