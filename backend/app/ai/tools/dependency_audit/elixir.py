from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class ElixirDependencyAuditor(DependencyAuditorBase):
    """
    Audits Elixir dependencies declared through Mix.

    Supported manifests:
        - mix.exs
        - mix.lock

    The directory containing mix.exs defines the Elixir project boundary.

    The auditor is read-only.
    """

    ecosystem = "elixir"

    SOURCE_EXTENSIONS = {
        ".ex",
        ".exs",
    }

    IGNORED_DIRECTORIES = {
        ".git",
        ".elixir_ls",
        "_build",
        "deps",
        "cover",
        "tmp",
        "log",
        "node_modules",
        ".idea",
        ".vscode",
        ".cache",
        "vendor",
        "dist",
        "build",
        "target",
    }

    ELIXIR_STANDARD_LIBRARIES = {
        "access",
        "agent",
        "application",
        "atom",
        "base",
        "calendar",
        "code",
        "collectable",
        "config",
        "date",
        "datetime",
        "decimal",
        "dict",
        "dynamic_supervisor",
        "enum",
        "exception",
        "file",
        "file_system",
        "gen_event",
        "gen_server",
        "gen_statem",
        "inspect",
        "integer",
        "io",
        "kernel",
        "list",
        "logger",
        "macro",
        "map",
        "map_set",
        "module",
        "node",
        "option_parser",
        "path",
        "port",
        "process",
        "protocol",
        "range",
        "record",
        "registry",
        "set",
        "stream",
        "string",
        "supervisor",
        "system",
        "task",
        "time",
        "tuple",
        "uri",
        "version",
    }

    def audit(self) -> dict[str, Any]:
        """
        Audit every Mix project discovered by ManifestDiscovery.
        """

        mix_manifests = [
            manifest
            for manifest in self.manifests
            if manifest.name == "mix.exs"
        ]

        if not mix_manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary="No mix.exs manifest was found.",
                projects=[],
            )

        projects: list[dict[str, Any]] = []
        problems: list[dict[str, Any]] = []

        for manifest in mix_manifests:
            project_result = self._audit_project(manifest)

            projects.append(project_result)

            problems.extend(
                project_result.get("problems", [])
            )

        if problems:
            status = "ISSUES_FOUND"
            success = False
            summary = (
                "Elixir dependency audit found "
                f"{len(problems)} potential issue(s)."
            )
        else:
            status = "PASS"
            success = True
            summary = (
                "Elixir dependency audit completed successfully "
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

        aliases = self._collect_project_aliases(
            manifest.path
        )

        requires = self._collect_elixir_requires(
            project_root
        )

        external_requires = {
            requirement
            for requirement in requires
            if not self._is_standard_library(requirement)
            and not self._is_local_module(
                requirement,
                aliases,
                project_root,
            )
        }

        missing_declarations: list[dict[str, Any]] = []

        for requirement in sorted(external_requires):
            dependency = self._resolve_dependency(
                requirement,
                declared,
            )

            if dependency is None:
                missing_declarations.append(
                    {
                        "require": requirement,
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
            "source_requires": sorted(requires),
            "external_requires": sorted(
                external_requires
            ),
            "missing_declarations": missing_declarations,
            "problems": project_problems,
        }

    def _collect_declared_dependencies(
        self,
        mix_file: Path,
    ) -> set[str]:
        try:
            source = mix_file.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return set()

        declared: set[str] = set()

        pattern = re.compile(
            r"""
            \{\s*
            :?
            (?P<name>[a-zA-Z0-9_]+)
            \s*,\s*
            ["']
            """,
            re.VERBOSE,
        )

        for match in pattern.finditer(source):
            dependency = self._normalize_dependency_name(
                match.group("name")
            )

            if dependency:
                declared.add(dependency)

        return declared

    def _collect_elixir_requires(
        self,
        project_root: Path,
    ) -> set[str]:
        requires: set[str] = set()

        mix_file = project_root / "mix.exs"

        for path in self._walk_source_files(project_root):
            # mix.exs is the dependency manifest/project definition.
            # It contains `use Mix.Project`, which must not be treated
            # as an application dependency.
            if path.resolve() == mix_file.resolve():
                continue

            try:
                source = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            except OSError:
                continue

            requires.update(
                self._extract_requires(source)
            )

        return requires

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
                if directory not in self.IGNORED_DIRECTORIES
            ]

            current_path = Path(current_root)

            for filename in files:
                path = current_path / filename

                if path.suffix.lower() in self.SOURCE_EXTENSIONS:
                    yield path

    @staticmethod
    def _extract_requires(
        source: str,
    ) -> set[str]:
        requires: set[str] = set()

        # Common Elixir forms:
        #
        # alias Phoenix.Controller
        # import Ecto.Query
        # use Plug.Router
        #
        # We capture the root module because that is what generally
        # identifies the external dependency.
        module_patterns = [
            re.compile(
                r"""^\s*alias\s+([A-Z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*)""",
                re.MULTILINE,
            ),
            re.compile(
                r"""^\s*import\s+([A-Z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*)""",
                re.MULTILINE,
            ),
            re.compile(
                r"""^\s*use\s+([A-Z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*)""",
                re.MULTILINE,
            ),
            re.compile(
                r"""^\s*require\s+([A-Z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*)""",
                re.MULTILINE,
            ),
        ]

        for pattern in module_patterns:
            for match in pattern.finditer(source):
                module = match.group(1).strip()

                if module:
                    requires.add(module)

        return requires

    def _is_standard_library(
        self,
        requirement: str,
    ) -> bool:
        root_module = requirement.split(".", 1)[0]

        return root_module.lower() in {
            library.lower()
            for library in self.ELIXIR_STANDARD_LIBRARIES
        }

    @staticmethod
    def _collect_project_aliases(
        mix_file: Path,
    ) -> set[str]:
        """
        Collect obvious local project module roots.

        Mix projects commonly define modules such as:
            MyApp
            MyAppWeb

        These are not external dependencies.
        """

        try:
            source = mix_file.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return set()

        aliases: set[str] = set()

        app_pattern = re.compile(
            r"""def\s+project\s+do[\s\S]*?app:\s*:([a-zA-Z0-9_]+)""",
            re.MULTILINE,
        )

        for match in app_pattern.finditer(source):
            app_name = match.group(1)

            if app_name:
                aliases.add(
                    RubyStyleModuleName.normalize(
                        app_name
                    )
                )

        return aliases

    def _is_local_module(
        self,
        requirement: str,
        aliases: set[str],
        project_root: Path,
    ) -> bool:
        root_module = requirement.split(".", 1)[0]

        normalized_root = (
            RubyStyleModuleName.normalize(
                root_module
            )
        )

        if normalized_root in aliases:
            return True

        source_root = project_root / "lib"

        if not source_root.exists():
            return False

        for path in self._walk_source_files(source_root):
            try:
                source = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            except OSError:
                continue

            pattern = re.compile(
                rf"""^\s*defmodule\s+{re.escape(normalized_root)}(?:\.|\s)""",
                re.MULTILINE,
            )

            if pattern.search(source):
                return True

        return False
    def _resolve_dependency(
        self,
        requirement: str,
        declared: set[str],
    ) -> str | None:
        normalized_requirement = (
            requirement.strip()
        )

        root_module = normalized_requirement.split(
            ".",
            1,
        )[0]

        root_lower = root_module.lower()

        normalized_declared = {
            self._normalize_dependency_name(
                dependency
            )
            for dependency in declared
        }

        mappings = {
            "phoenix": "phoenix",
            "plug": "plug",
            "ecto": "ecto",
            "ectoquery": "ecto",
            "jason": "jason",
            "httpoison": "httpoison",
            "tesla": "tesla",
            "finch": "finch",
            "req": "req",
            "nimbleparsec": "nimble_parsec",
            "telemetry": "telemetry",
            "oban": "oban",
            "exunit": "ex_unit",
            "broadway": "broadway",
            "cowboy": "cowboy",
            "castore": "castore",
            "phoenix_live_view": "phoenix_live_view",
        }

        dependency_name = mappings.get(
            root_lower
        )

        if dependency_name:
            if dependency_name in normalized_declared:
                return dependency_name

            return None

        if root_lower in normalized_declared:
            return root_lower

        return None

    @staticmethod
    def _normalize_dependency_name(
        dependency: str,
    ) -> str:
        return (
            dependency
            .strip()
            .lower()
        )


class RubyStyleModuleName:
    """
    Small helper for converting Mix application atoms into
    Elixir module roots.

    Example:
        :my_app -> MyApp
    """

    @staticmethod
    def normalize(value: str) -> str:
        parts = value.strip().split("_")

        return "".join(
            part[:1].upper() + part[1:]
            for part in parts
            if part
        )