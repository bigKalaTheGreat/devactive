from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class GoDependencyAuditor(DependencyAuditorBase):
    """
    Dependency auditor for Go projects.

    Each go.mod defines the boundary of a Go project.

    The auditor:
        - discovers Go source files relative to go.mod
        - reads module declarations from go.mod
        - discovers Go imports
        - ignores Go standard-library packages
        - ignores local packages belonging to the project module
        - detects external module usage
        - detects undeclared external dependencies
        - supports multiple Go projects in one repository
        - remains read-only

    No project directory names are hard-coded.
    """

    ecosystem = "go"

    IGNORED_DIRECTORIES = {
        ".git",
        "vendor",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "dist",
        "build",
        "coverage",
        ".cache",
        ".next",
        ".turbo",
        ".idea",
        ".vscode",
        "target",
        "bin",
        "obj",
    }

    SOURCE_EXTENSIONS = {
        ".go",
    }

    def audit(self) -> dict[str, Any]:
        """
        Audit every go.mod discovered by ManifestDiscovery.
        """

        go_manifests = [
            manifest
            for manifest in self.manifests
            if manifest.ecosystem == "go"
            and manifest.name == "go.mod"
        ]

        if not go_manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary=(
                    "Go source was detected, but no "
                    "go.mod manifest was found."
                ),
                manifests=[
                    {
                        "name": manifest.name,
                        "path": str(manifest.path),
                    }
                    for manifest in self.manifests
                ],
                projects=[],
                source_modules=[],
                external_modules=[],
                declared_dependencies=[],
                missing_declarations=[],
                problems=[],
            )

        projects: list[dict[str, Any]] = []

        all_problems: list[dict[str, Any]] = []
        all_source_modules: set[str] = set()
        all_external_modules: set[str] = set()
        all_declared_dependencies: set[str] = set()
        all_missing_declarations: list[dict[str, Any]] = []

        for manifest in go_manifests:
            # The directory containing go.mod defines the
            # Go project boundary.
            project_root = manifest.path.parent

            project_result = self._audit_project(
                project_root,
                manifest,
            )

            projects.append(project_result)

            all_problems.extend(
                project_result.get(
                    "problems",
                    [],
                )
            )

            all_source_modules.update(
                project_result.get(
                    "source_modules",
                    [],
                )
            )

            all_external_modules.update(
                project_result.get(
                    "external_modules",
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
                "Go dependency audit found "
                f"{len(all_problems)} potential issue(s) "
                f"across {len(projects)} project(s)."
            )
        else:
            status = "PASS"
            success = True

            summary = (
                "Go dependency audit completed "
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
                for manifest in go_manifests
            ],
            projects=projects,
            source_modules=sorted(
                all_source_modules
            ),
            external_modules=sorted(
                all_external_modules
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
        Audit one Go project.

        project_root is always derived from the location
        of go.mod.
        """

        module_path = self._read_module_path(
            manifest.path
        )

        declared = self._collect_declared_dependencies(
            manifest.path
        )

        source_modules = self._collect_go_imports(
            project_root
        )

        external_modules: set[str] = set()
        missing_declarations: list[
            dict[str, Any]
        ] = []

        for import_path in sorted(source_modules):
            if self._is_go_builtin(import_path):
                continue

            if self._is_local_import(
                import_path,
                module_path,
            ):
                continue

            dependency = self._resolve_declared_module(
                import_path,
                declared,
            )

            if dependency is None:
                dependency = self._module_from_import(
                    import_path
                )

            external_modules.add(
                dependency
            )

            if dependency in declared:
                continue

            missing_declarations.append(
                {
                    "import": import_path,
                    "module": dependency,
                }
            )

        problems: list[dict[str, Any]] = []

        for item in missing_declarations:
            problems.append(
                {
                    "type": "undeclared_dependency",
                    "import": item["import"],
                    "module": item["module"],
                    "manifest": str(manifest.path),
                    "project_root": str(project_root),
                    "message": (
                        f"Go import '{item['import']}' "
                        f"appears to come from module "
                        f"'{item['module']}', but that module "
                        f"is not declared in "
                        f"'{manifest.path.name}'."
                    ),
                }
            )

        return {
            "project_root": str(project_root),
            "manifest": str(manifest.path),
            "module": module_path,
            "status": (
                "ISSUES_FOUND"
                if problems
                else "PASS"
            ),
            "success": not problems,
            "source_modules": sorted(
                source_modules
            ),
            "external_modules": sorted(
                external_modules
            ),
            "declared_dependencies": sorted(
                declared
            ),
            "missing_declarations": (
                missing_declarations
            ),
            "problems": problems,
        }

    def _collect_go_imports(
        self,
        project_root: Path,
    ) -> set[str]:
        """
        Collect imports from all usable .go source files.
        """

        modules: set[str] = set()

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

            modules.update(
                self._imports_from_source(
                    source
                )
            )

        return modules

    def _source_files(
        self,
        project_root: Path,
    ) -> list[Path]:
        """
        Discover Go source files inside the project boundary.

        Generated/build directories are excluded.
        """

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
        """
        Extract imports from Go source.

        Supports:

            import "fmt"

            import (
                "fmt"
                "net/http"
                "github.com/example/project"
            )

            import (
                alias "github.com/example/project"
                _ "github.com/example/plugin"
                . "github.com/example/package"
            )
        """

        modules: set[str] = set()

        # Single-line imports.
        single_import_pattern = (
            r'(?m)^\s*import\s+'
            r'(?:[A-Za-z_][A-Za-z0-9_]*\s+)?'
            r'"([^"]+)"'
        )

        for match in re.finditer(
            single_import_pattern,
            source,
        ):
            import_path = match.group(1)

            if self._is_ignored_import(
                import_path
            ):
                continue

            modules.add(import_path)

        # Import blocks.
        block_pattern = (
            r'(?ms)^\s*import\s*\((.*?)\)'
        )

        for block_match in re.finditer(
            block_pattern,
            source,
        ):
            block = block_match.group(1)

            for match in re.finditer(
                r'(?:^|\n)\s*'
                r'(?:[A-Za-z_][A-Za-z0-9_]*\s+)?'
                r'"([^"]+)"',
                block,
            ):
                import_path = match.group(1)

                if self._is_ignored_import(
                    import_path
                ):
                    continue

                modules.add(import_path)

        return modules

    def _is_ignored_import(
        self,
        import_path: str,
    ) -> bool:
        """
        Ignore imports that clearly reference generated,
        excluded, or local filesystem artifacts.
        """

        normalized = import_path.replace(
            "\\",
            "/",
        )

        if not normalized:
            return True

        if normalized == "C":
            return True

        parts = [
            part
            for part in normalized.split("/")
            if part
        ]

        return any(
            part in self.IGNORED_DIRECTORIES
            for part in parts
        )

    def _read_module_path(
        self,
        manifest_path: Path,
    ) -> str | None:
        """
        Read the module declaration from go.mod.

        Supports UTF-8 files with or without a BOM.
        """

        try:
            content = manifest_path.read_text(
                encoding="utf-8-sig"
            )
        except (
            OSError,
            UnicodeDecodeError,
        ):
            return None

        for line in content.splitlines():
            line = line.strip()

            if not line:
                continue

            if line.startswith("//"):
                continue

            if line.startswith("module "):
                module = line[
                    len("module "):
                ].strip()

                if module:
                    return module

        return None
    def _collect_declared_dependencies(
        self,
        manifest_path: Path,
    ) -> set[str]:
        """
        Read module dependencies from go.mod.

        Supports:

            require github.com/gin-gonic/gin v1.10.0

        and:

            require (
                github.com/gin-gonic/gin v1.10.0
                github.com/jackc/pgx/v5 v5.7.2
            )

        Version information is intentionally ignored.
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

        # Single require statements.
        single_pattern = (
            r"(?m)^\s*require\s+"
            r"([^\s/]+(?:/[^\s]+)*)"
            r"\s+v?[^\s]+"
        )

        for match in re.finditer(
            single_pattern,
            content,
        ):
            module = self._normalize_module_name(
                match.group(1)
            )

            if module:
                declared.add(module)

        # Require blocks.
        block_pattern = (
            r"(?ms)^\s*require\s*\((.*?)\)"
        )

        for block_match in re.finditer(
            block_pattern,
            content,
        ):
            block = block_match.group(1)

            for line in block.splitlines():
                line = line.strip()

                if not line:
                    continue

                if line.startswith("//"):
                    continue

                # Remove inline comments.
                line = line.split(
                    "//",
                    1,
                )[0].strip()

                if not line:
                    continue

                parts = line.split()

                if len(parts) < 2:
                    continue

                module = self._normalize_module_name(
                    parts[0]
                )

                if module:
                    declared.add(module)

        return declared

    def _resolve_declared_module(
        self,
        import_path: str,
        declared: set[str],
    ) -> str | None:
        """
        Resolve an import path to the most specific declared
        Go module.

        Example:

            import:
                github.com/jackc/pgx/v5/stdlib

            declaration:
                github.com/jackc/pgx/v5

        returns:

            github.com/jackc/pgx/v5
        """

        matches = [
            module
            for module in declared
            if (
                import_path == module
                or import_path.startswith(
                    module + "/"
                )
            )
        ]

        if not matches:
            return None

        return max(
            matches,
            key=len,
        )

    def _module_from_import(
        self,
        import_path: str,
    ) -> str:
        """
        Estimate the owning module from an import path.

        For common Go modules this is:

            github.com/user/project
            gitlab.com/user/project
            golang.org/x/tools
            example.com/project

        The declared-module resolver is preferred whenever
        possible.
        """

        parts = import_path.split("/")

        if len(parts) <= 3:
            return import_path

        first = parts[0].lower()

        # Standard hosted module patterns.
        if first in {
            "github.com",
            "gitlab.com",
            "bitbucket.org",
            "gitee.com",
            "codeberg.org",
        }:
            return "/".join(parts[:3])

        if first == "golang.org":
            if len(parts) >= 3:
                return "/".join(parts[:3])

        if first == "google.golang.org":
            return "/".join(parts[:3])

        if first == "go.uber.org":
            return "/".join(parts[:3])

        # Generic domain-based module.
        return "/".join(parts[:3])

    def _is_local_import(
        self,
        import_path: str,
        module_path: str | None,
    ) -> bool:
        """
        Determine whether an import belongs to the current
        Go project.

        The project's module declaration is the source of truth.
        """

        if not module_path:
            return False

        return (
            import_path == module_path
            or import_path.startswith(
                module_path + "/"
            )
        )

    def _is_go_builtin(
        self,
        import_path: str,
    ) -> bool:
        """
        Determine whether an import is part of the Go
        standard library.

        Go standard-library import paths do not contain
        a domain component such as github.com or example.com.
        """

        if not import_path:
            return True

        if import_path.startswith(
            (
                "github.com/",
                "gitlab.com/",
                "bitbucket.org/",
                "gitee.com/",
                "codeberg.org/",
                "golang.org/",
                "google.golang.org/",
                "go.uber.org/",
            )
        ):
            return False

        first_component = import_path.split(
            "/",
            1,
        )[0]

        # A domain-like first component indicates an
        # external module.
        if "." in first_component:
            return False

        return True

    @staticmethod
    def _normalize_module_name(
        name: str,
    ) -> str:
        return name.strip().rstrip("/")