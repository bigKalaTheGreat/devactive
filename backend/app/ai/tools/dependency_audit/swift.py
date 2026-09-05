from __future__ import annotations

import os
import re

from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class SwiftDependencyAuditor(DependencyAuditorBase):
    """
    Audits Swift dependencies declared through Package.swift.

    Supported manifests:
        - Package.swift
        - Package.resolved

    The directory containing Package.swift defines the Swift
    project boundary.

    The auditor is read-only.
    """

    ecosystem = "swift"

    SOURCE_EXTENSIONS = {
        ".swift",
    }

    IGNORED_DIRECTORIES = {
        ".git",
        ".build",
        ".swiftpm",
        "DerivedData",
        "build",
        "dist",
        "coverage",
        "vendor",
        "node_modules",
        ".idea",
        ".vscode",
    }

    SWIFT_STANDARD_MODULES = {
        "Foundation",
        "FoundationNetworking",
        "FoundationXML",
        "Dispatch",
        "Darwin",
        "Glibc",
        "CoreFoundation",
        "CoreGraphics",
        "CoreLocation",
        "CoreMedia",
        "CoreVideo",
        "Security",
        "System",
        "UIKit",
        "AppKit",
        "SwiftUI",
        "Combine",
        "OSLog",
        "Observation",
        "XCTest",
        "Testing",
    }

    def audit(self) -> dict[str, Any]:
        package_manifests = [
            manifest
            for manifest in self.manifests
            if manifest.name == "Package.swift"
        ]

        if not package_manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary="No Package.swift manifest was found.",
                projects=[],
            )

        projects: list[dict[str, Any]] = []
        problems: list[dict[str, Any]] = []

        for manifest in package_manifests:
            project_result = self._audit_project(manifest)

            projects.append(project_result)

            problems.extend(
                project_result.get("problems", [])
            )

        if problems:
            status = "ISSUES_FOUND"
            success = False
            summary = (
                "Swift dependency audit found "
                f"{len(problems)} potential issue(s)."
            )
        else:
            status = "PASS"
            success = True
            summary = (
                "Swift dependency audit completed successfully "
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

        imports = self._collect_swift_imports(
            project_root
        )

        external_imports = {
            module
            for module in imports
            if not self._is_standard_module(module)
            and not self._is_local_module(
                module,
                project_root,
            )
        }

        missing_declarations: list[dict[str, Any]] = []

        for module in sorted(external_imports):
            dependency = self._resolve_dependency(
                module,
                declared,
            )

            if dependency is None:
                missing_declarations.append(
                    {
                        "import": module,
                        "dependency": self._normalize_dependency_name(
                            module
                        ),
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
        package_file: Path,
    ) -> set[str]:
        """
        Extract dependency identities from Package.swift.

        Supports common declarations such as:

            .package(
                url: "https://github.com/Alamofire/Alamofire.git",
                from: "5.0.0"
            )

            .package(
                url: "https://github.com/apple/swift-nio.git",
                from: "2.0.0"
            )

            .package(
                name: "SomePackage",
                url: "https://example.com/SomePackage.git",
                from: "1.0.0"
            )
        """

        try:
            source = package_file.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return set()

        declared: set[str] = set()

        url_pattern = re.compile(
            r"""
            \.package
            \s*\(
            [^)]*?
            url\s*:\s*
            ["']
            (?P<url>[^"']+)
            ["']
            """,
            re.VERBOSE | re.DOTALL,
        )

        for match in url_pattern.finditer(source):
            url = match.group("url").strip()

            dependency = self._dependency_name_from_url(
                url
            )

            if dependency:
                declared.add(dependency)

        name_pattern = re.compile(
            r"""
            \.package
            \s*\(
            [^)]*?
            name\s*:\s*
            ["']
            (?P<name>[^"']+)
            ["']
            """,
            re.VERBOSE | re.DOTALL,
        )

        for match in name_pattern.finditer(source):
            name = self._normalize_dependency_name(
                match.group("name")
            )

            if name:
                declared.add(name)

        return declared

    def _collect_swift_imports(
        self,
        project_root: Path,
    ) -> set[str]:
        imports: set[str] = set()

        package_file = project_root / "Package.swift"

        for path in self._walk_source_files(
            project_root
        ):
            # Package.swift is the Swift Package Manager manifest.
            # Its `import PackageDescription` statement is part of
            # the package definition and must not be treated as an
            # application dependency.
            if path.resolve() == package_file.resolve():
                continue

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
                r"""
                ^\s*
                import
                (?:\s+(?:class|struct|enum|protocol|func|var|let))?
                \s+
                ([A-Za-z_][A-Za-z0-9_.]*)
                """,
                re.MULTILINE | re.VERBOSE,
            ),
        ]

        for pattern in patterns:
            for match in pattern.finditer(source):
                module = match.group(1).strip()

                if module:
                    imports.add(
                        module
                    )

        return imports

    def _is_standard_module(
        self,
        module: str,
    ) -> bool:
        root_module = module.split(".", 1)[0]

        return root_module in self.SWIFT_STANDARD_MODULES

    @staticmethod
    def _is_local_module(
        module: str,
        project_root: Path,
    ) -> bool:
        """
        Determine whether an imported module is provided by the
        current Swift project.

        SwiftPM modules are commonly represented by directories
        containing Swift source files.
        """

        module_name = module.split(".", 1)[0]

        candidates = [
            project_root / module_name,
            project_root / "Sources" / module_name,
            project_root / "Tests" / module_name,
        ]

        for candidate in candidates:
            if candidate.is_dir():
                return True

            if candidate.with_suffix(".swift").is_file():
                return True

        return False

    def _resolve_dependency(
        self,
        module: str,
        declared: set[str],
    ) -> str | None:
        normalized_module = self._normalize_dependency_name(
            module
        )

        if normalized_module in declared:
            return normalized_module

        root_module = normalized_module.split(".", 1)[0]

        if root_module in declared:
            return root_module

        mappings = {
            "alamofire": "alamofire",
            "nio": "swift-nio",
            "swift_nio": "swift-nio",
            "vapor": "vapor",
            "async_http_client": "async-http-client",
            "argument_parser": "swift-argument-parser",
            "swiftlog": "swift-log",
            "logging": "swift-log",
            "swift_metrics": "swift-metrics",
            "metrics": "swift-metrics",
        }

        mapped_dependency = mappings.get(
            normalized_module
        )

        if mapped_dependency in declared:
            return mapped_dependency

        mapped_dependency = mappings.get(
            root_module
        )

        if mapped_dependency in declared:
            return mapped_dependency

        return None

    @staticmethod
    def _dependency_name_from_url(
        url: str,
    ) -> str:
        value = url.rstrip("/")

        if value.endswith(".git"):
            value = value[:-4]

        return value.rsplit("/", 1)[-1].strip().lower()

    @staticmethod
    def _normalize_dependency_name(
        dependency: str,
    ) -> str:
        value = dependency.strip()

        if value.endswith(".git"):
            value = value[:-4]

        return value.lower()