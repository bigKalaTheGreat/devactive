from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class PHPDependencyAuditor(DependencyAuditorBase):
    """
    Audits PHP dependencies declared through Composer.

    Supported manifests:
        - composer.json
        - composer.lock

    The directory containing composer.json defines the PHP project
    boundary.

    The auditor is read-only. It does not:
        - install packages
        - modify composer.json
        - modify composer.lock
        - run composer commands
    """

    ecosystem = "php"

    SOURCE_EXTENSIONS = {
        ".php",
    }

    IGNORED_DIRECTORIES = {
        ".git",
        ".idea",
        ".vscode",
        ".phpunit.cache",
        "vendor",
        "node_modules",
        ".next",
        "dist",
        "build",
        "target",
        "coverage",
        "bin",
        "obj",
        ".cache",
    }

    BUILTIN_NAMESPACES = {
        "App",
        "PHP",
        "Exception",
        "Error",
        "Closure",
        "Generator",
        "stdClass",
        "DateTime",
        "DateTimeImmutable",
        "DateTimeInterface",
        "DateInterval",
        "DatePeriod",
        "Throwable",
        "Stringable",
        "Traversable",
        "Iterator",
        "IteratorAggregate",
        "Countable",
        "ArrayAccess",
        "Serializable",
        "JsonSerializable",
        "Reflector",
        "ReflectionClass",
        "ReflectionMethod",
        "ReflectionFunction",
        "ReflectionProperty",
        "ReflectionObject",
        "ReflectionException",
        "LogicException",
        "RuntimeException",
        "InvalidArgumentException",
        "UnexpectedValueException",
        "OutOfBoundsException",
        "OutOfRangeException",
        "OverflowException",
        "UnderflowException",
        "DomainException",
        "LengthException",
        "RangeException",
        "BadFunctionCallException",
        "BadMethodCallException",
        "ArithmeticError",
        "AssertionError",
        "DivisionByZeroError",
        "ErrorException",
        "ParseError",
        "TypeError",
        "ValueError",
    }

    def audit(self) -> dict[str, Any]:
        """
        Audit every Composer project discovered by ManifestDiscovery.
        """

        composer_manifests = [
            manifest
            for manifest in self.manifests
            if manifest.name == "composer.json"
        ]

        if not composer_manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary="No composer.json manifest was found.",
                projects=[],
            )

        projects: list[dict[str, Any]] = []
        problems: list[dict[str, Any]] = []

        for manifest in composer_manifests:
            project_result = self._audit_project(manifest)

            projects.append(project_result)

            problems.extend(
                project_result.get("problems", [])
            )

        if problems:
            status = "ISSUES_FOUND"
            success = False
            summary = (
                "PHP dependency audit found "
                f"{len(problems)} potential issue(s)."
            )
        else:
            status = "PASS"
            success = True
            summary = (
                "PHP dependency audit completed successfully "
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
        """
        Audit one Composer project.

        The directory containing composer.json is the project root.
        """

        project_root = manifest.path.parent

        declared = self._collect_declared_dependencies(
            manifest.path
        )

        namespaces = self._collect_php_namespaces(
            project_root
        )

        external_namespaces = {
            namespace
            for namespace in namespaces
            if not self._is_builtin_namespace(namespace)
            and not self._is_local_namespace(
                namespace,
                project_root,
            )
        }

        missing_declarations: list[dict[str, Any]] = []

        for namespace in sorted(external_namespaces):
            package = self._resolve_package(
                namespace,
                declared,
            )

            if package is None:
                missing_declarations.append(
                    {
                        "namespace": namespace,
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
            "source_namespaces": sorted(namespaces),
            "external_namespaces": sorted(
                external_namespaces
            ),
            "missing_declarations": missing_declarations,
            "problems": project_problems,
        }

    def _collect_declared_dependencies(
        self,
        composer_path: Path,
    ) -> set[str]:
        """
        Collect dependencies from composer.json.

        Both production and development dependencies are considered
        declarations because source code may legitimately use either
        during the project lifecycle.
        """

        try:
            data = json.loads(
                composer_path.read_text(
                    encoding="utf-8-sig"
                )
            )
        except (OSError, json.JSONDecodeError):
            return set()

        declared: set[str] = set()

        for section in (
            "require",
            "require-dev",
        ):
            dependencies = data.get(
                section,
                {},
            )

            if not isinstance(
                dependencies,
                dict,
            ):
                continue

            for dependency in dependencies:
                normalized = self._normalize_package_name(
                    dependency
                )

                if normalized:
                    declared.add(normalized)

        return declared

    def _collect_php_namespaces(
        self,
        project_root: Path,
    ) -> set[str]:
        """
        Collect namespaces imported by PHP source files.

        This currently focuses on Composer-style namespace imports:

            use Vendor\\Package\\ClassName;

        Aliased imports are also supported because the namespace before
        the final class/function/constant is extracted.
        """

        namespaces: set[str] = set()

        for path in self._walk_source_files(
            project_root
        ):
            try:
                source = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            except OSError:
                continue

            namespaces.update(
                self._extract_namespaces(source)
            )

        return namespaces

    def _walk_source_files(
        self,
        project_root: Path,
    ):
        """
        Walk PHP source files while respecting project boundaries.
        """

        for current_root, directories, files in __import__(
            "os"
        ).walk(project_root):

            directories[:] = [
                directory
                for directory in directories
                if directory
                not in self.IGNORED_DIRECTORIES
            ]

            current_path = Path(current_root)

            for filename in files:
                path = current_path / filename

                if path.suffix.lower() in self.SOURCE_EXTENSIONS:
                    yield path

    @staticmethod
    def _extract_namespaces(
        source: str,
    ) -> set[str]:
        """
        Extract imported PHP namespaces.

        Examples:

            use Illuminate\\Http\\Request;
            use Symfony\\Component\\HttpFoundation\\Response;
            use GuzzleHttp\\Client;

        are normalized to:

            Illuminate\\Http
            Symfony\\Component\\HttpFoundation
            GuzzleHttp
        """

        namespaces: set[str] = set()

        pattern = re.compile(
            r"^\s*use\s+"
            r"([A-Za-z_][A-Za-z0-9_]*(?:\\[A-Za-z_][A-Za-z0-9_]*)*)"
            r"(?:\s+as\s+[A-Za-z_][A-Za-z0-9_]*)?"
            r"\s*;",
            re.MULTILINE,
        )

        for match in pattern.finditer(source):
            imported = match.group(1).strip()

            if not imported:
                continue

            namespace = PHPDependencyAuditor._namespace_without_symbol(
                imported
            )

            if namespace:
                namespaces.add(namespace)

        return namespaces

    @staticmethod
    def _namespace_without_symbol(
        imported: str,
    ) -> str:
        """
        Remove the class/function/constant portion from an imported
        namespace when possible.

        Composer package namespaces normally begin with the first
        namespace segment or first two namespace segments.

        The complete imported namespace is retained here because package
        resolution is prefix based.
        """

        parts = [
            part
            for part in imported.split("\\")
            if part
        ]

        if not parts:
            return ""

        # Keep the namespace structure intact. Package resolution later
        # determines the appropriate Composer package by prefix.
        return "\\".join(parts)

    def _is_builtin_namespace(
        self,
        namespace: str,
    ) -> bool:
        """
        Determine whether a namespace belongs to PHP itself.
        """

        first = namespace.split("\\", 1)[0]

        return first in self.BUILTIN_NAMESPACES

    def _is_local_namespace(
        self,
        namespace: str,
        project_root: Path,
    ) -> bool:
        """
        Determine whether an imported namespace belongs to the local
        application.

        Composer applications commonly define local namespaces through
        the autoload.psr-4 / autoload.psr-0 configuration.

        For example:

            "autoload": {
                "psr-4": {
                    "App\\\\": "src/"
                }
            }

        means App\\Services\\UserService is local.
        """

        composer_path = project_root / "composer.json"

        try:
            data = json.loads(
                composer_path.read_text(
                    encoding="utf-8-sig"
                )
            )
        except (OSError, json.JSONDecodeError):
            return False

        autoload_sections = (
            data.get("autoload", {}),
            data.get("autoload-dev", {}),
        )

        for autoload in autoload_sections:
            if not isinstance(autoload, dict):
                continue

            for section_name in (
                "psr-4",
                "psr-0",
            ):
                mappings = autoload.get(
                    section_name,
                    {},
                )

                if not isinstance(
                    mappings,
                    dict,
                ):
                    continue

                for prefix in mappings:
                    normalized_prefix = prefix.rstrip("\\")

                    if (
                        namespace == normalized_prefix
                        or namespace.startswith(
                            normalized_prefix + "\\"
                        )
                    ):
                        return True

        return False

    def _resolve_package(
        self,
        namespace: str,
        declared: set[str],
    ) -> str | None:
        """
        Resolve a PHP namespace to a declared Composer package.

        Composer package names are generally:

            vendor/package

        while PHP namespaces are generally:

            Vendor\\Package\\...

        Therefore the first two namespace segments are used as the
        primary package-name heuristic.

        Explicit known mappings handle common namespace/package
        differences.
        """

        normalized_namespace = namespace.strip("\\")
        parts = normalized_namespace.split("\\")

        if len(parts) < 2:
            return None

        vendor = parts[0].lower()
        package_name = parts[1].lower()

        candidate = f"{vendor}/{package_name}"

        normalized_declared = {
            self._normalize_package_name(
                dependency
            )
            for dependency in declared
        }

        if candidate in normalized_declared:
            return candidate

        known_mappings = {
            "guzzlehttp\\": "guzzlehttp/guzzle",
            "psr\\http-message": "psr/http-message",
            "psr\\container": "psr/container",
            "psr\\log": "psr/log",
            "symfony\\component": "symfony",
            "illuminate\\": "illuminate",
            "doctrine\\": "doctrine",
            "monolog\\": "monolog/monolog",
            "laravel\\": "laravel/framework",
            "phpunit\\": "phpunit/phpunit",
            "ramsey\\": "ramsey",
            "nesbot\\": "nesbot/carbon",
        }

        namespace_lower = normalized_namespace.lower()

        for prefix, dependency_prefix in known_mappings.items():
            if namespace_lower.startswith(
                prefix.lower()
            ):
                candidates = [
                    dependency
                    for dependency in normalized_declared
                    if dependency == dependency_prefix
                    or dependency.startswith(
                        dependency_prefix.rstrip("/")
                        + "/"
                    )
                ]

                if candidates:
                    return max(
                        candidates,
                        key=len,
                    )

                # Important: do not return an undeclared package.
                return None

        # Generic Composer convention:
        #
        # Namespace Vendor\\Package\\...
        # Package   vendor/package
        #
        # Only accept the candidate when it is actually declared.
        if candidate in normalized_declared:
            return candidate

        return None

    @staticmethod
    def _normalize_package_name(
        package: str,
    ) -> str:
        return package.strip().lower()
