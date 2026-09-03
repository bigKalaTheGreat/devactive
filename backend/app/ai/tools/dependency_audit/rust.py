from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class RustDependencyAuditor(DependencyAuditorBase):
    """
    Dependency auditor for Rust projects.

    Each Cargo.toml defines the boundary of a Rust project.

    The auditor:
        - discovers Rust source files relative to Cargo.toml
        - reads package metadata from Cargo.toml
        - discovers Rust crate usage
        - distinguishes standard-library crates
        - distinguishes local project crates/modules
        - detects external crate usage
        - detects undeclared external dependencies
        - supports multiple Rust projects in one repository
        - remains read-only

    No project directory names are hard-coded.
    """

    ecosystem = "rust"

    IGNORED_DIRECTORIES = {
        ".git",
        "target",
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
        "vendor",
        "bin",
        "obj",
    }

    SOURCE_EXTENSIONS = {
        ".rs",
    }

    STANDARD_CRATES = {
        "alloc",
        "core",
        "proc_macro",
        "std",
        "test",
    }

    def audit(self) -> dict[str, Any]:
        """
        Audit every Cargo.toml discovered by ManifestDiscovery.
        """

        cargo_manifests = [
            manifest
            for manifest in self.manifests
            if manifest.ecosystem == "rust"
            and manifest.name == "Cargo.toml"
        ]

        if not cargo_manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary=(
                    "Rust source was detected, but no "
                    "Cargo.toml manifest was found."
                ),
                manifests=[
                    {
                        "name": manifest.name,
                        "path": str(manifest.path),
                    }
                    for manifest in self.manifests
                ],
                projects=[],
                source_crates=[],
                external_crates=[],
                declared_dependencies=[],
                missing_declarations=[],
                problems=[],
            )

        projects: list[dict[str, Any]] = []

        all_problems: list[dict[str, Any]] = []
        all_source_crates: set[str] = set()
        all_external_crates: set[str] = set()
        all_declared_dependencies: set[str] = set()
        all_missing_declarations: list[dict[str, Any]] = []

        for manifest in cargo_manifests:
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

            all_source_crates.update(
                project_result.get(
                    "source_crates",
                    [],
                )
            )

            all_external_crates.update(
                project_result.get(
                    "external_crates",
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
                "Rust dependency audit found "
                f"{len(all_problems)} potential issue(s) "
                f"across {len(projects)} project(s)."
            )
        else:
            status = "PASS"
            success = True

            summary = (
                "Rust dependency audit completed "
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
                for manifest in cargo_manifests
            ],
            projects=projects,
            source_crates=sorted(
                all_source_crates
            ),
            external_crates=sorted(
                all_external_crates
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
        Audit one Rust project.

        project_root is always derived from the
        location of Cargo.toml.
        """

        package_name = self._read_package_name(
            manifest.path
        )

        declared = self._collect_declared_dependencies(
            manifest.path
        )

        source_crates = self._collect_rust_imports(
            project_root
        )

        external_crates: set[str] = set()
        missing_declarations: list[
            dict[str, Any]
        ] = []

        for crate in sorted(source_crates):
            if self._is_standard_crate(crate):
                continue

            if self._is_local_crate(
                crate,
                package_name,
                project_root,
            ):
                continue

            dependency = self._resolve_declared_crate(
                crate,
                declared,
            )

            if dependency is None:
                dependency = crate

            external_crates.add(
                dependency
            )

            if dependency in declared:
                continue

            missing_declarations.append(
                {
                    "crate": crate,
                    "dependency": dependency,
                }
            )

        problems: list[dict[str, Any]] = []

        for item in missing_declarations:
            problems.append(
                {
                    "type": "undeclared_dependency",
                    "crate": item["crate"],
                    "dependency": item["dependency"],
                    "manifest": str(manifest.path),
                    "project_root": str(project_root),
                    "message": (
                        f"Rust crate '{item['crate']}' "
                        f"appears to be an external dependency "
                        f"but '{item['dependency']}' is not "
                        f"declared in '{manifest.path.name}'."
                    ),
                }
            )

        return {
            "project_root": str(project_root),
            "manifest": str(manifest.path),
            "package": package_name,
            "status": (
                "ISSUES_FOUND"
                if problems
                else "PASS"
            ),
            "success": not problems,
            "source_crates": sorted(
                source_crates
            ),
            "external_crates": sorted(
                external_crates
            ),
            "declared_dependencies": sorted(
                declared
            ),
            "missing_declarations": (
                missing_declarations
            ),
            "problems": problems,
        }

    def _collect_rust_imports(
        self,
        project_root: Path,
    ) -> set[str]:
        crates: set[str] = set()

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

            crates.update(
                self._crates_from_source(
                    source
                )
            )

        return crates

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

    def _crates_from_source(
        self,
        source: str,
    ) -> set[str]:
        crates: set[str] = set()

        patterns = [
            r"(?m)^\s*use\s+([A-Za-z_][A-Za-z0-9_]*)",
            r"(?m)^\s*extern\s+crate\s+([A-Za-z_][A-Za-z0-9_]*)",
        ]

        for pattern in patterns:
            for match in re.finditer(
                pattern,
                source,
            ):
                crates.add(
                    match.group(1)
                )

        return crates

    def _read_package_name(
        self,
        manifest_path: Path,
    ) -> str | None:
        """
        Read the package name from Cargo.toml.

        This intentionally uses a lightweight parser rather
        than requiring a TOML dependency.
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

        in_package = False

        for line in content.splitlines():
            stripped = line.strip()

            if not stripped:
                continue

            if stripped.startswith("[") and stripped.endswith("]"):
                in_package = (
                    stripped == "[package]"
                )
                continue

            if not in_package:
                continue

            match = re.match(
                r'name\s*=\s*["\']([^"\']+)["\']',
                stripped,
            )

            if match:
                return match.group(1)

        return None

    def _collect_declared_dependencies(
        self,
        manifest_path: Path,
    ) -> set[str]:
        """
        Collect dependency names from Cargo.toml.

        Supports:
            [dependencies]
            [dev-dependencies]
            [build-dependencies]

        This first version intentionally focuses on
        dependency declaration names rather than versions.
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

        dependency_sections = {
            "[dependencies]",
            "[dev-dependencies]",
            "[build-dependencies]",
        }

        in_dependency_section = False

        for line in content.splitlines():
            stripped = line.strip()

            if not stripped:
                continue

            if stripped.startswith("[") and stripped.endswith("]"):
                in_dependency_section = (
                    stripped in dependency_sections
                )
                continue

            if not in_dependency_section:
                continue

            if stripped.startswith("#"):
                continue

            match = re.match(
                r"([A-Za-z_][A-Za-z0-9_-]*)\s*=",
                stripped,
            )

            if not match:
                continue

            declared.add(
                self._normalize_crate_name(
                    match.group(1)
                )
            )

        return declared

    def _resolve_declared_crate(
        self,
        crate: str,
        declared: set[str],
    ) -> str | None:
        normalized = self._normalize_crate_name(
            crate
        )

        if normalized in declared:
            return normalized

        return None

    def _is_local_crate(
        self,
        crate: str,
        package_name: str | None,
        project_root: Path,
    ) -> bool:
        """
        Determine whether a Rust crate/module belongs to the local project.

        A Rust project can contain local modules whose names do not match
        the Cargo package name, for example:

            package = "devactive_test"

            src/
                main.rs
                config.rs

        with:

            mod config;
            use config::name;

        Local modules must not be reported as external dependencies.
        """

        normalized_crate = self._normalize_crate_name(
            crate
        )

        # The package itself is always local.
        if package_name:
            if (
                normalized_crate
                == self._normalize_crate_name(
                    package_name
                )
            ):
                return True

        source_root = project_root / "src"

        if not source_root.exists():
            return False

        # Rust module declarations commonly resolve to:
        #
        # src/<module>.rs
        # src/<module>/mod.rs
        #
        module_file = source_root / f"{normalized_crate}.rs"
        module_directory = (
            source_root
            / normalized_crate
            / "mod.rs"
        )

        if module_file.is_file():
            return True

        if module_directory.is_file():
            return True

        return False

    def _is_standard_crate(
        self,
        crate: str,
    ) -> bool:
        return crate in self.STANDARD_CRATES

    @staticmethod
    def _normalize_crate_name(
        name: str,
    ) -> str:
        return name.strip().replace(
            "-",
            "_",
        )