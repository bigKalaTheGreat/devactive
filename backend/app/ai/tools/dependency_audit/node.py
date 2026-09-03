from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class NodeDependencyAuditor(DependencyAuditorBase):
    """
    Dependency auditor for Node.js projects.

    Each package.json defines the boundary of a Node project.

    The auditor:
        - discovers source files relative to package.json
        - reads dependency declarations from package.json
        - discovers TypeScript/JavaScript path aliases
        - ignores local imports
        - ignores Node.js built-ins
        - ignores generated/build directories
        - detects undeclared external packages
        - prevents generated paths from entering source_modules

    This auditor is read-only.
    """

    ecosystem = "node"

    IGNORED_DIRECTORIES = {
        ".git",
        "node_modules",
        ".next",
        "dist",
        "build",
        "coverage",
        ".cache",
        ".turbo",
        ".vite",
        ".parcel-cache",
        ".yarn",
        "out",
        ".output",
        ".nuxt",
        ".svelte-kit",
    }

    SOURCE_EXTENSIONS = {
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".mjs",
        ".cjs",
        ".mts",
        ".cts",
    }

    CONFIG_FILES = {
        "tsconfig.json",
        "jsconfig.json",
    }

    NODE_BUILTINS = {
        "assert",
        "assert/strict",
        "async_hooks",
        "buffer",
        "child_process",
        "cluster",
        "console",
        "constants",
        "crypto",
        "dgram",
        "diagnostics_channel",
        "dns",
        "dns/promises",
        "domain",
        "events",
        "fs",
        "fs/promises",
        "http",
        "http2",
        "https",
        "module",
        "net",
        "os",
        "path",
        "path/posix",
        "path/win32",
        "perf_hooks",
        "process",
        "punycode",
        "querystring",
        "readline",
        "readline/promises",
        "repl",
        "stream",
        "stream/consumers",
        "stream/promises",
        "stream/web",
        "string_decoder",
        "sys",
        "timers",
        "timers/promises",
        "tls",
        "trace_events",
        "tty",
        "url",
        "util",
        "util/types",
        "v8",
        "vm",
        "wasi",
        "worker_threads",
        "zlib",
    }

    def audit(self) -> dict[str, Any]:
        package_manifests = [
            manifest
            for manifest in self.manifests
            if manifest.ecosystem == "node"
            and manifest.name == "package.json"
        ]

        if not package_manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary=(
                    "Node.js source was detected, but no "
                    "package.json manifest was found."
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

        for manifest in package_manifests:
            # The package.json location defines the Node project boundary.
            project_root = manifest.path.parent

            project_result = self._audit_project(
                project_root,
                manifest,
            )

            projects.append(project_result)

            all_problems.extend(
                project_result.get("problems", [])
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
                "Node.js dependency audit found "
                f"{len(all_problems)} potential issue(s) "
                f"across {len(projects)} project(s)."
            )
        else:
            status = "PASS"
            success = True
            summary = (
                "Node.js dependency audit completed "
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
                for manifest in package_manifests
            ],
            projects=projects,
            source_modules=sorted(all_source_modules),
            external_modules=sorted(all_external_modules),
            declared_dependencies=sorted(
                all_declared_dependencies
            ),
            missing_declarations=all_missing_declarations,
            problems=all_problems,
        )

    def _audit_project(
        self,
        project_root: Path,
        manifest: Manifest,
    ) -> dict[str, Any]:
        aliases = self._load_path_aliases(
            project_root
        )

        source_modules = self._collect_node_imports(
            project_root
        )

        declared = self._collect_declared_dependencies(
            manifest
        )

        external_modules: set[str] = set()
        missing_declarations: list[dict[str, Any]] = []

        for module in sorted(source_modules):
            if self._is_node_builtin(module):
                continue

            if self._is_local_import(
                module,
                project_root,
                aliases,
            ):
                continue

            package_name = self._package_name(module)

            external_modules.add(package_name)

            if package_name in declared:
                continue

            missing_declarations.append(
                {
                    "module": module,
                    "package": package_name,
                }
            )

        problems: list[dict[str, Any]] = []

        for item in missing_declarations:
            problems.append(
                {
                    "type": "undeclared_dependency",
                    "module": item["module"],
                    "package": item["package"],
                    "manifest": str(manifest.path),
                    "project_root": str(project_root),
                    "message": (
                        f"Node module '{item['module']}' "
                        f"appears to come from package "
                        f"'{item['package']}', but that package "
                        f"is not declared in "
                        f"'{manifest.path.name}'."
                    ),
                }
            )

        return {
            "project_root": str(project_root),
            "manifest": str(manifest.path),
            "aliases": aliases,
            "status": (
                "ISSUES_FOUND"
                if problems
                else "PASS"
            ),
            "success": not problems,
            "source_modules": sorted(source_modules),
            "external_modules": sorted(external_modules),
            "declared_dependencies": sorted(declared),
            "missing_declarations": missing_declarations,
            "problems": problems,
        }

    def _collect_node_imports(
        self,
        project_root: Path,
    ) -> set[str]:
        modules: set[str] = set()

        for path in self._source_files(project_root):
            try:
                source = path.read_text(
                    encoding="utf-8"
                )
            except (
                OSError,
                UnicodeDecodeError,
            ):
                continue

            imports = self._imports_from_source(source)

            for module in imports:
                if self._is_ignored_import(module):
                    continue

                modules.add(module)

        return modules

    def _is_ignored_import(
        self,
        module: str,
    ) -> bool:
        """
        Ignore imports that point into generated or excluded
        directories.

        This is a defensive filter in addition to _source_files().
        It prevents generated paths such as './.next/...' from
        appearing in the discovered module list even if a source
        file references them.
        """

        normalized = module.replace("\\", "/")

        parts = [
            part
            for part in normalized.split("/")
            if part
        ]

        return any(
            part in self.IGNORED_DIRECTORIES
            for part in parts
        )

    def _imports_from_source(
        self,
        source: str,
    ) -> set[str]:
        modules: set[str] = set()

        patterns = [
            r"""(?:import|export)\s+(?:[\s\S]*?\s+from\s+)?["']([^"']+)["']""",
            r"""require\s*\(\s*["']([^"']+)["']\s*\)""",
            r"""import\s*\(\s*["']([^"']+)["']\s*\)""",
        ]

        for pattern in patterns:
            for match in re.finditer(
                pattern,
                source,
                flags=re.MULTILINE,
            ):
                modules.add(match.group(1))

        return modules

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

            if path.suffix.lower() not in self.SOURCE_EXTENSIONS:
                continue

            files.append(path)

        return files

    def _load_path_aliases(
        self,
        project_root: Path,
    ) -> dict[str, list[str]]:
        """
        Discover TypeScript/JavaScript path aliases.

        Supports:
            tsconfig.json
            jsconfig.json

        Example:

            "@/*": ["./*"]

        becomes:

            {
                "@/*": ["./*"]
            }

        The aliases are discovered from the project itself.
        Nothing is hard-coded for a particular repository.
        """

        config_path = self._find_config_file(
            project_root
        )

        if config_path is None:
            return {}

        try:
            raw = config_path.read_text(
                encoding="utf-8"
            )
        except (
            OSError,
            UnicodeDecodeError,
        ):
            return {}

        try:
            data = json.loads(
                self._strip_json_comments(raw)
            )
        except json.JSONDecodeError:
            return {}

        if not isinstance(data, dict):
            return {}

        compiler_options = data.get(
            "compilerOptions",
            {},
        )

        if not isinstance(
            compiler_options,
            dict,
        ):
            return {}

        paths = compiler_options.get(
            "paths",
            {},
        )

        if not isinstance(paths, dict):
            return {}

        aliases: dict[str, list[str]] = {}

        for alias, targets in paths.items():
            if not isinstance(alias, str):
                continue

            if not isinstance(targets, list):
                continue

            valid_targets = [
                target
                for target in targets
                if isinstance(target, str)
            ]

            if not valid_targets:
                continue

            normalized_alias = self._normalize_alias(
                alias
            )

            if normalized_alias:
                aliases[normalized_alias] = valid_targets

        return aliases

    def _find_config_file(
        self,
        project_root: Path,
    ) -> Path | None:
        for filename in (
            "tsconfig.json",
            "jsconfig.json",
        ):
            path = project_root / filename

            if path.is_file():
                return path

        return None

    def _is_local_import(
        self,
        module: str,
        project_root: Path,
        aliases: dict[str, list[str]],
    ) -> bool:
        if (
            module.startswith(".")
            or module.startswith("/")
            or module.startswith("\\")
        ):
            return True

        if self._matches_path_alias(
            module,
            aliases,
        ):
            return True

        return False

    def _matches_path_alias(
        self,
        module: str,
        aliases: dict[str, list[str]],
    ) -> bool:
        for alias in aliases:
            if "*" in alias:
                prefix, suffix = alias.split(
                    "*",
                    1,
                )

                if not module.startswith(prefix):
                    continue

                if suffix and not module.endswith(
                    suffix
                ):
                    continue

                return True

            if module == alias:
                return True

        return False

    @staticmethod
    def _normalize_alias(
        alias: str,
    ) -> str:
        """
        Preserve wildcard aliases such as '@/*'.

        The wildcard is required by _matches_path_alias()
        to correctly match imports such as '@/components/...'.
        """

        return alias.strip()

    @staticmethod
    def _strip_json_comments(
        content: str,
    ) -> str:
        """
        Remove JavaScript-style comments from JSON while
        preserving comment-like sequences inside strings.

        This allows tsconfig.json/jsconfig.json files containing
        comments to be parsed safely.
        """

        result: list[str] = []

        in_string = False
        escape = False
        in_line_comment = False
        in_block_comment = False

        index = 0

        while index < len(content):
            char = content[index]

            if in_line_comment:
                if char in "\r\n":
                    in_line_comment = False
                    result.append(char)
                else:
                    result.append(" ")

                index += 1
                continue

            if in_block_comment:
                if (
                    char == "*"
                    and index + 1 < len(content)
                    and content[index + 1] == "/"
                ):
                    result.append(" ")
                    result.append(" ")

                    index += 2
                    in_block_comment = False
                    continue

                if char in "\r\n":
                    result.append(char)
                else:
                    result.append(" ")

                index += 1
                continue

            if in_string:
                result.append(char)

                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False

                index += 1
                continue

            if char == '"':
                in_string = True
                result.append(char)

                index += 1
                continue

            if (
                char == "/"
                and index + 1 < len(content)
                and content[index + 1] == "/"
            ):
                result.append(" ")
                result.append(" ")

                index += 2
                in_line_comment = True
                continue

            if (
                char == "/"
                and index + 1 < len(content)
                and content[index + 1] == "*"
            ):
                result.append(" ")
                result.append(" ")

                index += 2
                in_block_comment = True
                continue

            result.append(char)
            index += 1

        return "".join(result)

    def _collect_declared_dependencies(
        self,
        manifest: Manifest,
    ) -> set[str]:
        declared: set[str] = set()

        try:
            with manifest.path.open(
                "r",
                encoding="utf-8",
            ) as file:
                data = json.load(file)
        except (
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ):
            return declared

        if not isinstance(data, dict):
            return declared

        for section in (
            "dependencies",
            "devDependencies",
            "peerDependencies",
            "optionalDependencies",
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

            for package_name in dependencies:
                normalized = (
                    self._normalize_package_name(
                        package_name
                    )
                )

                if normalized:
                    declared.add(normalized)

        return declared

    def _is_node_builtin(
        self,
        module: str,
    ) -> bool:
        if module.startswith("node:"):
            return True

        return module in self.NODE_BUILTINS

    def _package_name(
        self,
        module: str,
    ) -> str:
        if module.startswith("@"):
            parts = module.split("/")

            if len(parts) >= 2:
                return self._normalize_package_name(
                    "/".join(parts[:2])
                )

        return self._normalize_package_name(
            module.split("/")[0]
        )

    @staticmethod
    def _normalize_package_name(
        name: str,
    ) -> str:
        return name.strip().lower()