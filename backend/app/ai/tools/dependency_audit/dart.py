from __future__ import annotations

import os
import re

from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class DartDependencyAuditor(DependencyAuditorBase):
    """
    Audits Dart and Flutter dependencies declared through pubspec.yaml.

    Supported manifests:
        - pubspec.yaml
        - pubspec.lock

    The directory containing pubspec.yaml defines the Dart project
    boundary.

    The auditor is read-only.
    """

    ecosystem = "dart"

    SOURCE_EXTENSIONS = {
        ".dart",
    }

    IGNORED_DIRECTORIES = {
        ".git",
        ".dart_tool",
        ".idea",
        ".vscode",
        "build",
        "dist",
        "coverage",
        "node_modules",
        "vendor",
        "target",
        ".cache",
        ".gradle",
        "ios",
        "android",
        "web",
        "windows",
        "macos",
        "linux",
    }

    DART_STANDARD_LIBRARIES = {
        "async",
        "collection",
        "convert",
        "core",
        "developer",
        "ffi",
        "html",
        "io",
        "isolate",
        "js",
        "math",
        "mirrors",
        "typed_data",
        "vm_service",
    }

    FLUTTER_SDK_PACKAGES = {
        "flutter",
        "flutter_test",
        "flutter_driver",
        "flutter_localizations",
    }

    def audit(self) -> dict[str, Any]:
        """
        Audit every Dart/Flutter project discovered by
        ManifestDiscovery.
        """

        pubspec_manifests = [
            manifest
            for manifest in self.manifests
            if manifest.name == "pubspec.yaml"
        ]

        if not pubspec_manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary="No pubspec.yaml manifest was found.",
                projects=[],
            )

        projects: list[dict[str, Any]] = []
        problems: list[dict[str, Any]] = []

        for manifest in pubspec_manifests:
            project_result = self._audit_project(manifest)

            projects.append(project_result)

            problems.extend(
                project_result.get("problems", [])
            )

        if problems:
            status = "ISSUES_FOUND"
            success = False
            summary = (
                "Dart dependency audit found "
                f"{len(problems)} potential issue(s)."
            )
        else:
            status = "PASS"
            success = True
            summary = (
                "Dart dependency audit completed successfully "
                f"for {len(projects)} project(s)."
            )

        return self.result(
            status=status,
            success=success,
            summary=summary,
            problems=problems,
            projects=projects,
        )

    def _audit_project(
        self,
        manifest: Manifest,
    ) -> dict[str, Any]:
        project_root = manifest.path.parent

        declared = self._collect_declared_dependencies(
            manifest.path
        )

        imports = self._collect_dart_imports(
            project_root
        )

        external_imports = {
            package
            for package in imports
            if not self._is_standard_library(package)
            and not self._is_flutter_sdk_package(package)
            and not self._is_local_import(
                package,
                project_root,
            )
        }

        missing_declarations: list[dict[str, Any]] = []

        for package in sorted(external_imports):
            dependency = self._resolve_dependency(
                package,
                declared,
            )

            if dependency is None:
                missing_declarations.append(
                    {
                        "import": package,
                        "package": self._package_from_import(package),
                    }
                )

        project_problems = [
            {
                "type": "undeclared_dependency",
                **item,
            }
            for item in missing_declarations
        ]

        return {
            "project": manifest.name,
            "project_root": str(project_root),
            "project_file": str(manifest.path),
            "declared_dependencies": sorted(declared),
            "source_imports": sorted(imports),
            "external_imports": sorted(external_imports),
            "missing_declarations": missing_declarations,
            "problems": project_problems,
        }

    def _collect_declared_dependencies(
        self,
        pubspec: Path,
    ) -> set[str]:
        """
        Extract dependency names from the dependency sections of
        pubspec.yaml.

        This intentionally uses a lightweight parser rather than
        requiring PyYAML.

        It recognizes:

            dependencies:
              http: ^1.0.0
              provider: ^6.0.0

            dev_dependencies:
              flutter_test:
                sdk: flutter
              test: ^1.0.0

        """

        try:
            source = pubspec.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return set()

        declared: set[str] = set()

        in_dependency_section = False
        section_indent: int | None = None

        for line in source.splitlines():
            stripped = line.strip()

            if not stripped or stripped.startswith("#"):
                continue

            indent = len(line) - len(line.lstrip())

            section_match = re.match(
                r"^(dependencies|dev_dependencies|dependency_overrides)\s*:",
                stripped,
            )

            if section_match:
                in_dependency_section = True
                section_indent = indent
                continue

            if not in_dependency_section:
                continue

            if section_indent is not None:
                if (
                    indent <= section_indent
                    and not stripped.startswith("#")
                ):
                    in_dependency_section = False
                    section_indent = None
                    continue

            dependency_match = re.match(
                r"^([A-Za-z0-9_-]+)\s*:",
                stripped,
            )

            if not dependency_match:
                continue

            dependency = self._normalize_dependency_name(
                dependency_match.group(1)
            )

            if dependency:
                declared.add(dependency)

        return declared

    def _collect_dart_imports(
        self,
        project_root: Path,
    ) -> set[str]:
        imports: set[str] = set()

        for path in self._walk_source_files(project_root):
            try:
                source = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            except OSError:
                continue

            imports.update(
                self._extract_imports(source)
            )

        return imports

    def _walk_source_files(
        self,
        project_root: Path,
    ):
        for current_root, directories, files in os.walk(
            project_root
        ):
            directories[:] = [
                directory
                for directory in directories
                if directory not in self.IGNORED_DIRECTORIES
            ]

            current_path = Path(current_root)

            for filename in files:
                path = current_path / filename

                if path.suffix.lower() in self.SOURCE_EXTENSIONS:
                    yield path

    @staticmethod
    def _extract_imports(
        source: str,
    ) -> set[str]:
        imports: set[str] = set()

        patterns = [
            re.compile(
                r"""^\s*import\s+['"]([^'"]+)['"]""",
                re.MULTILINE,
            ),
            re.compile(
                r"""^\s*export\s+['"]([^'"]+)['"]""",
                re.MULTILINE,
            ),
            re.compile(
                r"""^\s*part\s+['"]([^'"]+)['"]""",
                re.MULTILINE,
            ),
        ]

        for pattern in patterns:
            for match in pattern.finditer(source):
                value = match.group(1).strip()

                if value:
                    imports.add(value)

        return imports

    def _is_standard_library(
        self,
        requirement: str,
    ) -> bool:
        if not requirement.startswith("dart:"):
            return False

        library = requirement.removeprefix(
            "dart:"
        ).split("/", 1)[0].lower()

        return library in {
            item.lower()
            for item in self.DART_STANDARD_LIBRARIES
        }

    def _is_flutter_sdk_package(
        self,
        requirement: str,
    ) -> bool:
        if not requirement.startswith("package:"):
            return False

        package = self._package_from_import(
            requirement
        )

        return package in {
            item.lower()
            for item in self.FLUTTER_SDK_PACKAGES
        }

    @staticmethod
    def _is_local_import(
        requirement: str,
        project_root: Path,
    ) -> bool:
        """
        Relative imports are always local to the current Dart project.
        """

        if requirement.startswith("./"):
            return True

        if requirement.startswith("../"):
            return True

        if requirement.startswith("/"):
            return True

        return False

    def _resolve_dependency(
        self,
        requirement: str,
        declared: set[str],
    ) -> str | None:
        if not requirement.startswith("package:"):
            return None

        package = self._package_from_import(
            requirement
        )

        if package in declared:
            return package

        return None

    @staticmethod
    def _package_from_import(
        requirement: str,
    ) -> str:
        """
        Convert:

            package:http/http.dart

        into:

            http
        """

        if not requirement.startswith("package:"):
            return requirement.strip().lower()

        value = requirement.removeprefix(
            "package:"
        )

        return value.split("/", 1)[0].strip().lower()

    @staticmethod
    def _normalize_dependency_name(
        dependency: str,
    ) -> str:
        return dependency.strip().lower()
