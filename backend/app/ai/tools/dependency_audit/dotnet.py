from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class DotNetDependencyAuditor(DependencyAuditorBase):
    """
    Dependency auditor for .NET projects.

    Supported project files:
        - .csproj
        - .fsproj
        - .vbproj

    The project file location defines the project boundary.

    This auditor:
        - reads PackageReference declarations
        - scans source files
        - detects external namespaces
        - ignores framework/local namespaces
        - reports undeclared NuGet dependencies

    It never modifies project files.
    """

    ecosystem = "dotnet"

    PROJECT_EXTENSIONS = {
        ".csproj",
        ".fsproj",
        ".vbproj",
    }

    SOURCE_EXTENSIONS = {
        ".cs",
        ".fs",
        ".fsx",
        ".vb",
    }

    IGNORED_DIRECTORIES = {
        ".git",
        ".vs",
        ".vscode",
        "bin",
        "obj",
        "packages",
        "node_modules",
        ".next",
        "dist",
        "build",
        "target",
        "coverage",
        ".idea",
    }

    FRAMEWORK_NAMESPACES = {
        "System",
        "Microsoft",
        "Windows",
        "WinRT",
        "NET",
    }

    def audit(self) -> dict[str, Any]:
        project_manifests = [
            manifest
            for manifest in self.manifests
            if manifest.path.suffix.lower()
            in self.PROJECT_EXTENSIONS
        ]

        if not project_manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary="No .NET project files were found.",
                projects=[],
            )

        projects = []

        for manifest in project_manifests:
            projects.append(
                self._audit_project(manifest)
            )

        problems = []

        for project in projects:
            problems.extend(
                project.get("problems", [])
            )

        if problems:
            status = "ISSUES_FOUND"
            success = False
            summary = (
                f".NET dependency audit found "
                f"{len(problems)} potential issue(s)."
            )
        else:
            status = "PASS"
            success = True
            summary = (
                ".NET dependency audit completed "
                "successfully."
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
        project_file = manifest.path
        project_root = project_file.parent

        declared_dependencies = (
            self._collect_declared_dependencies(
                project_file
            )
        )

        source_namespaces = (
            self._collect_source_namespaces(
                project_root
            )
        )

        external_namespaces = {
            namespace
            for namespace in source_namespaces
            if not self._is_framework_namespace(namespace)
            and not self._is_local_namespace(
                namespace,
                project_root,
            )
        }

        missing_dependencies = []

        for namespace in sorted(external_namespaces):
            package = self._resolve_package(
                namespace,
                declared_dependencies,
            )

            if package is None:
                missing_dependencies.append(
                    {
                        "namespace": namespace,
                    }
                )

        problems = [
            {
                "type": "undeclared_dependency",
                "namespace": item["namespace"],
            }
            for item in missing_dependencies
        ]

        return {
            "project": project_file.name,
            "project_root": str(project_root),
            "project_file": str(project_file),
            "declared_dependencies": sorted(
                declared_dependencies
            ),
            "source_namespaces": sorted(
                source_namespaces
            ),
            "external_namespaces": sorted(
                external_namespaces
            ),
            "missing_declarations": missing_dependencies,
            "problems": problems,
        }

    def _collect_declared_dependencies(
        self,
        project_file: Path,
    ) -> set[str]:
        dependencies: set[str] = set()

        try:
            tree = ET.parse(project_file)
        except (ET.ParseError, OSError):
            return dependencies

        root = tree.getroot()

        for element in root.iter():
            tag = self._strip_xml_namespace(
                element.tag
            )

            if tag != "PackageReference":
                continue

            include = element.attrib.get(
                "Include"
            )

            if include:
                dependencies.add(
                    include.strip()
                )

        return dependencies

    def _collect_source_namespaces(
        self,
        project_root: Path,
    ) -> set[str]:
        namespaces: set[str] = set()

        for path in self._walk_source_files(
            project_root
        ):
            try:
                content = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            except OSError:
                continue

            namespaces.update(
                self._extract_namespaces(
                    content
                )
            )

        return namespaces

    def _walk_source_files(
        self,
        project_root: Path,
    ):
        for current_root, directories, files in __import__(
            "os"
        ).walk(project_root):
            directories[:] = [
                directory
                for directory in directories
                if directory
                not in self.IGNORED_DIRECTORIES
            ]

            current_path = Path(
                current_root
            )

            for filename in files:
                path = current_path / filename

                if (
                    path.suffix.lower()
                    in self.SOURCE_EXTENSIONS
                ):
                    yield path

    @staticmethod
    def _extract_namespaces(
        content: str,
    ) -> set[str]:
        namespaces: set[str] = set()

        patterns = [
            r"^\s*using\s+(?:static\s+)?([A-Za-z_][\w.]*)\s*;",
            r"^\s*Imports\s+([A-Za-z_][\w.]*)",
            r"^\s*open\s+([A-Za-z_][\w.]*)",
        ]

        for pattern in patterns:
            for match in re.finditer(
                pattern,
                content,
                re.MULTILINE,
            ):
                namespaces.add(
                    match.group(1).strip()
                )

        return namespaces

    def _is_framework_namespace(
        self,
        namespace: str,
    ) -> bool:
        root = namespace.split(
            ".",
            1,
        )[0]

        return (
            root in self.FRAMEWORK_NAMESPACES
        )

    def _is_local_namespace(
        self,
        namespace: str,
        project_root: Path,
    ) -> bool:
        """
        Determine whether a namespace belongs to
        the local project.

        This intentionally uses project-local source
        namespaces rather than hard-coded project names.
        """

        namespace_parts = namespace.split(".")

        if not namespace_parts:
            return False

        first_part = namespace_parts[0]

        for path in self._walk_source_files(
            project_root
        ):
            try:
                content = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            except OSError:
                continue

            namespace_matches = re.findall(
                r"^\s*namespace\s+([A-Za-z_][\w.]*)",
                content,
                re.MULTILINE,
            )

            for local_namespace in namespace_matches:
                if (
                    namespace == local_namespace
                    or namespace.startswith(
                        local_namespace + "."
                    )
                ):
                    return True

                if (
                    first_part
                    == local_namespace.split(
                        ".",
                        1,
                    )[0]
                ):
                    return True

        return False

    def _resolve_package(
        self,
        namespace: str,
        declared_dependencies: set[str],
    ) -> str | None:
        """
        Resolve a source namespace to a declared NuGet package.

        A package is considered resolved only when the corresponding
        NuGet dependency is actually declared by the project.

        Returning None means the namespace appears to require an
        external package that is not declared.
        """

        mappings = {
            "Newtonsoft.Json": "Newtonsoft.Json",
            "Serilog": "Serilog",
            "AutoMapper": "AutoMapper",
            "MediatR": "MediatR",
            "FluentValidation": "FluentValidation",
            "Swashbuckle": "Swashbuckle.AspNetCore",
            "Dapper": "Dapper",
            "Npgsql": "Npgsql",
            "Pomelo.EntityFrameworkCore": (
                "Pomelo.EntityFrameworkCore"
            ),
            "Microsoft.EntityFrameworkCore": (
                "Microsoft.EntityFrameworkCore"
            ),
            "Microsoft.Extensions": (
                "Microsoft.Extensions"
            ),
        }

        for namespace_prefix, package_prefix in mappings.items():
            if (
                namespace == namespace_prefix
                or namespace.startswith(
                    namespace_prefix + "."
                )
            ):
                candidates = [
                    dependency
                    for dependency in declared_dependencies
                    if dependency == package_prefix
                    or dependency.startswith(
                        package_prefix + "."
                    )
                ]

                if candidates:
                    return max(
                        candidates,
                        key=len,
                    )

                return None

        namespace_root = namespace.split(
            ".",
            1,
        )[0]

        candidates = [
            dependency
            for dependency in declared_dependencies
            if dependency.lower()
            == namespace_root.lower()
            or dependency.lower().startswith(
                namespace_root.lower() + "."
            )
        ]

        if candidates:
            return max(
                candidates,
                key=len,
            )

        return None

    @staticmethod
    def _strip_xml_namespace(
        tag: str,
    ) -> str:
        if "}" in tag:
            return tag.rsplit(
                "}",
                1,
            )[1]

        return tag