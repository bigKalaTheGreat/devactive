from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class JVMDependencyAuditor(DependencyAuditorBase):
    """
    Dependency auditor for JVM projects.

    Supports:
        - Maven pom.xml
        - Gradle build.gradle
        - Gradle Kotlin DSL build.gradle.kts

    Each dependency manifest defines the boundary of its JVM project.

    The auditor:
        - discovers Java and Kotlin source files
        - discovers package imports
        - reads declared dependencies
        - distinguishes common JVM standard packages
        - detects external package usage
        - detects undeclared dependencies
        - supports multiple JVM projects
        - remains read-only

    No project directory names are hard-coded.
    """

    ecosystem = "jvm"

    IGNORED_DIRECTORIES = {
        ".git",
        ".gradle",
        ".idea",
        ".vscode",
        "build",
        "target",
        "out",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "dist",
        "coverage",
        ".cache",
        ".next",
        ".turbo",
        "vendor",
        "bin",
        "obj",
    }

    SOURCE_EXTENSIONS = {
        ".java",
        ".kt",
        ".kts",
    }

    STANDARD_ROOT_PACKAGES = {
        "java",
        "javax",
        "jakarta",
        "kotlin",
        "kotlinx",
    }

    def audit(self) -> dict[str, Any]:
        """
        Audit every JVM dependency manifest discovered by
        ManifestDiscovery.
        """

        jvm_manifests = [
            manifest
            for manifest in self.manifests
            if manifest.ecosystem == "jvm"
        ]

        if not jvm_manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary=(
                    "JVM source was detected, but no supported "
                    "JVM dependency manifest was found."
                ),
                manifests=[],
                projects=[],
                source_packages=[],
                external_packages=[],
                declared_dependencies=[],
                missing_declarations=[],
                problems=[],
            )

        projects: list[dict[str, Any]] = []

        all_problems: list[dict[str, Any]] = []
        all_source_packages: set[str] = set()
        all_external_packages: set[str] = set()
        all_declared_dependencies: set[str] = set()
        all_missing_declarations: list[dict[str, Any]] = []

        for manifest in jvm_manifests:
            project_root = manifest.path.parent

            project_result = self._audit_project(
                project_root,
                manifest,
            )

            projects.append(project_result)

            all_problems.extend(
                project_result.get("problems", [])
            )

            all_source_packages.update(
                project_result.get(
                    "source_packages",
                    [],
                )
            )

            all_external_packages.update(
                project_result.get(
                    "external_packages",
                    [],
                )
            )

            all_declared_dependencies.update(
                project_result.get(
                    "declared_dependencies",
                    [],
                )
            )

            all_missing_declarations.extend(
                project_result.get(
                    "missing_declarations",
                    [],
                )
            )

        if all_problems:
            status = "ISSUES_FOUND"
            success = False

            summary = (
                "JVM dependency audit found "
                f"{len(all_problems)} potential issue(s) "
                f"across {len(projects)} project(s)."
            )
        else:
            status = "PASS"
            success = True

            summary = (
                "JVM dependency audit completed "
                "without detecting undeclared dependencies "
                f"across {len(projects)} project(s)."
            )

        return self.result(
            status=status,
            success=success,
            summary=summary,
            manifests=[
                {
                    "name": manifest.name,
                    "path": str(manifest.path),
                }
                for manifest in jvm_manifests
            ],
            projects=projects,
            source_packages=sorted(
                all_source_packages
            ),
            external_packages=sorted(
                all_external_packages
            ),
            declared_dependencies=sorted(
                all_declared_dependencies
            ),
            missing_declarations=(
                all_missing_declarations
            ),
            problems=all_problems,
        )

    def _audit_project(
        self,
        project_root: Path,
        manifest: Manifest,
    ) -> dict[str, Any]:
        """
        Audit one JVM project.

        The project boundary is always derived from the
        manifest location.
        """

        declared = self._collect_declared_dependencies(
            manifest.path
        )

        source_packages = self._collect_imports(
            project_root
        )

        external_packages: set[str] = set()
        missing_declarations: list[dict[str, Any]] = []

        for package in sorted(source_packages):
            root_package = package.split(".", 1)[0]

            if self._is_standard_package(
                root_package
            ):
                continue

            dependency = self._resolve_declared_dependency(
                package,
                declared,
            )

            if dependency is None:
                dependency = root_package

            external_packages.add(
                dependency
            )

            if dependency in declared:
                continue

            missing_declarations.append(
                {
                    "package": package,
                    "dependency": dependency,
                }
            )

        problems: list[dict[str, Any]] = []

        for item in missing_declarations:
            problems.append(
                {
                    "type": "undeclared_dependency",
                    "package": item["package"],
                    "dependency": item["dependency"],
                    "manifest": str(manifest.path),
                    "project_root": str(project_root),
                    "message": (
                        f"JVM package '{item['package']}' "
                        f"appears to require dependency "
                        f"'{item['dependency']}', but it is not "
                        f"declared in '{manifest.path.name}'."
                    ),
                }
            )

        return {
            "project_root": str(project_root),
            "manifest": str(manifest.path),
            "status": (
                "ISSUES_FOUND"
                if problems
                else "PASS"
            ),
            "success": not problems,
            "source_packages": sorted(
                source_packages
            ),
            "external_packages": sorted(
                external_packages
            ),
            "declared_dependencies": sorted(
                declared
            ),
            "missing_declarations": (
                missing_declarations
            ),
            "problems": problems,
        }

    def _collect_imports(
        self,
        project_root: Path,
    ) -> set[str]:
        packages: set[str] = set()

        for path in self._source_files(
            project_root
        ):
            try:
                source = path.read_text(
                    encoding="utf-8"
                )
            except (
                OSError,
                UnicodeDecodeError,
            ):
                continue

            packages.update(
                self._imports_from_source(
                    source
                )
            )

        return packages

    def _source_files(
        self,
        project_root: Path,
    ) -> list[Path]:
        files: list[Path] = []

        for path in project_root.rglob("*"):
            if not path.is_file():
                continue

            relative_parts = path.relative_to(
                project_root
            ).parts

            if any(
                part in self.IGNORED_DIRECTORIES
                for part in relative_parts
            ):
                continue

            if path.suffix.lower() not in (
                self.SOURCE_EXTENSIONS
            ):
                continue

            files.append(path)

        return files

    def _imports_from_source(
        self,
        source: str,
    ) -> set[str]:
        packages: set[str] = set()

        pattern = (
            r"(?m)^\s*import\s+"
            r"(?:static\s+)?"
            r"([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+)"
        )

        for match in re.finditer(
            pattern,
            source,
        ):
            packages.add(
                match.group(1)
            )

        return packages

    def _collect_declared_dependencies(
        self,
        manifest_path: Path,
    ) -> set[str]:
        if manifest_path.name == "pom.xml":
            return self._parse_maven(
                manifest_path
            )

        if manifest_path.name in {
            "build.gradle",
            "build.gradle.kts",
        }:
            return self._parse_gradle(
                manifest_path
            )

        return set()

    def _parse_maven(
        self,
        manifest_path: Path,
    ) -> set[str]:
        """
        Collect Maven dependency coordinates.

        Returns artifact coordinates such as:

            org.springframework:spring-web

        """

        declared: set[str] = set()

        try:
            content = manifest_path.read_text(
                encoding="utf-8-sig"
            )
        except (
            OSError,
            UnicodeDecodeError,
        ):
            return declared

        dependency_pattern = re.compile(
            r"<dependency>\s*"
            r"(?:.*?\s*)?"
            r"<groupId>\s*"
            r"([^<]+)"
            r"</groupId>\s*"
            r"(?:.*?\s*)?"
            r"<artifactId>\s*"
            r"([^<]+)"
            r"</artifactId>",
            re.DOTALL,
        )

        for match in dependency_pattern.finditer(
            content
        ):
            group_id = match.group(1).strip()
            artifact_id = match.group(2).strip()

            if group_id and artifact_id:
                declared.add(
                    f"{group_id}:{artifact_id}"
                )

        return declared

    def _parse_gradle(
        self,
        manifest_path: Path,
    ) -> set[str]:
        """
        Collect Gradle dependency coordinates.

        Supports common forms such as:

            implementation "org.springframework:spring-web:..."
            implementation 'org.springframework:spring-web:...'
            implementation("org.springframework:spring-web:...")
            api("com.google.guava:guava:...")
        """

        declared: set[str] = set()

        try:
            content = manifest_path.read_text(
                encoding="utf-8-sig"
            )
        except (
            OSError,
            UnicodeDecodeError,
        ):
            return declared

        patterns = [
            r"""(?m)\b(?:implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly|annotationProcessor)\s*\(?\s*["']([^"']+)["']\s*\)?""",
        ]

        for pattern in patterns:
            for match in re.finditer(
                pattern,
                content,
            ):
                coordinate = match.group(1).strip()

                parts = coordinate.split(":")

                if len(parts) >= 2:
                    declared.add(
                        ":".join(parts[:2])
                    )

        return declared

    def _resolve_declared_dependency(
        self,
        package: str,
        declared: set[str],
    ) -> str | None:
        """
        Resolve a JVM package to a declared dependency coordinate.

        JVM package names and Maven/Gradle coordinates do not necessarily
        share the same namespace, so explicit package-to-coordinate mappings
        are used where known.
        """

        mappings = {
            "org.springframework": "org.springframework",
            "org.hibernate": "org.hibernate",
            "com.google.common": "com.google.guava",
            "com.google.gson": "com.google.code.gson",
            "com.fasterxml.jackson": "com.fasterxml.jackson.core",
            "org.apache.commons.lang3": "org.apache.commons:commons-lang3",
            "org.junit": "org.junit",
            "org.mockito": "org.mockito",
            "io.netty": "io.netty",
            "io.grpc": "io.grpc",
        }

        for package_prefix, dependency_prefix in mappings.items():
            if (
                package == package_prefix
                or package.startswith(
                    package_prefix + "."
                )
            ):
                if ":" in dependency_prefix:
                    if dependency_prefix in declared:
                        return dependency_prefix

                    return dependency_prefix

                candidates = [
                    dependency
                    for dependency in declared
                    if dependency.startswith(
                        dependency_prefix + ":"
                    )
                ]

                if candidates:
                    return max(
                        candidates,
                        key=len,
                    )

                return dependency_prefix

        return None

    def _dependency_matches_package(
        self,
        package: str,
        dependency: str,
    ) -> bool:
        """
        Determine whether a package can reasonably be
        associated with a declared dependency.
        """

        if ":" in dependency:
            group_id = dependency.split(
                ":",
                1,
            )[0]

            return (
                package == group_id
                or package.startswith(
                    group_id + "."
                )
            )

        return False

    def _is_standard_package(
        self,
        root_package: str,
    ) -> bool:
        return root_package in (
            self.STANDARD_ROOT_PACKAGES
        )