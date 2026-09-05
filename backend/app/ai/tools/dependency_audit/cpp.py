from __future__ import annotations

import json
import os
import re

from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class CPPDependencyAuditor(DependencyAuditorBase):
    """
    Audits C and C++ dependencies.

    Supported manifests:
        - CMakeLists.txt
        - conanfile.txt
        - conanfile.py
        - vcpkg.json

    The directory containing the dependency manifest defines the
    project boundary.

    The auditor is read-only.
    """

    ecosystem = "cpp"

    SOURCE_EXTENSIONS = {
        ".c",
        ".cc",
        ".cpp",
        ".cxx",
        ".h",
        ".hh",
        ".hpp",
        ".hxx",
    }

    IGNORED_DIRECTORIES = {
        ".git",
        ".idea",
        ".vscode",
        "build",
        "cmake-build-debug",
        "cmake-build-release",
        "dist",
        "target",
        "vendor",
        "node_modules",
        ".cache",
        "coverage",
        "bin",
        "obj",
        "out",
        ".vs",
    }

    C_STANDARD_HEADERS = {
        "assert.h",
        "complex.h",
        "ctype.h",
        "errno.h",
        "fenv.h",
        "float.h",
        "inttypes.h",
        "iso646.h",
        "limits.h",
        "locale.h",
        "math.h",
        "setjmp.h",
        "signal.h",
        "stdalign.h",
        "stdarg.h",
        "stdatomic.h",
        "stdbool.h",
        "stddef.h",
        "stdint.h",
        "stdio.h",
        "stdlib.h",
        "stdnoreturn.h",
        "string.h",
        "tgmath.h",
        "threads.h",
        "time.h",
        "uchar.h",
        "wchar.h",
        "wctype.h",
    }

    CPP_STANDARD_HEADERS = {
        "algorithm",
        "any",
        "array",
        "atomic",
        "bit",
        "bitset",
        "cassert",
        "cctype",
        "cerrno",
        "cfenv",
        "cfloat",
        "charconv",
        "chrono",
        "cinttypes",
        "climits",
        "clocale",
        "cmath",
        "codecvt",
        "compare",
        "complex",
        "concepts",
        "condition_variable",
        "coroutine",
        "cstddef",
        "cstdint",
        "cstdio",
        "cstdlib",
        "cstring",
        "ctime",
        "cwchar",
        "cwctype",
        "deque",
        "exception",
        "execution",
        "filesystem",
        "format",
        "forward_list",
        "fstream",
        "functional",
        "future",
        "initializer_list",
        "iomanip",
        "ios",
        "iosfwd",
        "iostream",
        "istream",
        "iterator",
        "latch",
        "limits",
        "list",
        "locale",
        "map",
        "memory",
        "memory_resource",
        "mutex",
        "new",
        "numbers",
        "numeric",
        "optional",
        "ostream",
        "queue",
        "random",
        "ranges",
        "ratio",
        "regex",
        "scoped_allocator",
        "set",
        "shared_mutex",
        "source_location",
        "span",
        "sstream",
        "stack",
        "stdexcept",
        "streambuf",
        "string",
        "string_view",
        "syncstream",
        "system_error",
        "thread",
        "tuple",
        "type_traits",
        "typeindex",
        "typeinfo",
        "unordered_map",
        "unordered_set",
        "utility",
        "valarray",
        "variant",
        "vector",
        "version",
    }

    def audit(self) -> dict[str, Any]:
        manifests = [
            manifest
            for manifest in self.manifests
            if manifest.name in {
                "CMakeLists.txt",
                "conanfile.txt",
                "conanfile.py",
                "vcpkg.json",
            }
        ]

        if not manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary="No C/C++ dependency manifest was found.",
                projects=[],
            )

        projects: list[dict[str, Any]] = []
        problems: list[dict[str, Any]] = []

        project_roots: set[Path] = set()

        for manifest in manifests:
            project_roots.add(manifest.path.parent)

        for project_root in sorted(
            project_roots,
            key=lambda path: str(path).lower(),
        ):
            project_result = self._audit_project(
                project_root
            )

            projects.append(project_result)

            problems.extend(
                project_result.get(
                    "problems",
                    [],
                )
            )

        if problems:
            status = "ISSUES_FOUND"
            success = False
            summary = (
                "C/C++ dependency audit found "
                f"{len(problems)} potential issue(s)."
            )
        else:
            status = "PASS"
            success = True
            summary = (
                "C/C++ dependency audit completed successfully "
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
        project_root: Path,
    ) -> dict[str, Any]:
        manifests = [
            manifest
            for manifest in self.manifests
            if manifest.path.parent == project_root
        ]

        declared = self._collect_declared_dependencies(
            manifests
        )

        includes = self._collect_includes(
            project_root
        )

        external_includes = {
            include
            for include in includes
            if not self._is_standard_header(include)
            and not self._is_local_include(
                include,
                project_root,
            )
        }

        missing_declarations: list[dict[str, Any]] = []

        for include in sorted(external_includes):
            dependency = self._resolve_dependency(
                include,
                declared,
            )

            if dependency is None:
                missing_declarations.append(
                    {
                        "include": include,
                        "dependency": self._dependency_from_include(
                            include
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
            "project_root": str(project_root),
            "manifests": [
                {
                    "name": manifest.name,
                    "path": str(manifest.path),
                }
                for manifest in manifests
            ],
            "declared_dependencies": sorted(declared),
            "source_includes": sorted(includes),
            "external_includes": sorted(
                external_includes
            ),
            "missing_declarations": missing_declarations,
            "problems": project_problems,
        }

    def _collect_declared_dependencies(
        self,
        manifests: list[Manifest],
    ) -> set[str]:
        declared: set[str] = set()

        for manifest in manifests:
            if manifest.name == "CMakeLists.txt":
                declared.update(
                    self._parse_cmake(
                        manifest.path
                    )
                )

            elif manifest.name == "conanfile.txt":
                declared.update(
                    self._parse_conan_txt(
                        manifest.path
                    )
                )

            elif manifest.name == "conanfile.py":
                declared.update(
                    self._parse_conan_py(
                        manifest.path
                    )
                )

            elif manifest.name == "vcpkg.json":
                declared.update(
                    self._parse_vcpkg(
                        manifest.path
                    )
                )

        return {
            self._normalize_dependency_name(
                dependency
            )
            for dependency in declared
            if dependency
        }

    def _collect_includes(
        self,
        project_root: Path,
    ) -> set[str]:
        includes: set[str] = set()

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

            includes.update(
                self._extract_includes(source)
            )

        return includes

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
    def _extract_includes(
        source: str,
    ) -> set[str]:
        includes: set[str] = set()

        pattern = re.compile(
            r"""
            ^\s*
            \#\s*include
            \s*
            [<"]
            ([^>"]+)
            [>"]
            """,
            re.MULTILINE | re.VERBOSE,
        )

        for match in pattern.finditer(source):
            include = match.group(1).strip()

            if include:
                includes.add(include)

        return includes

    def _is_standard_header(
        self,
        include: str,
    ) -> bool:
        value = include.strip()

        if value in self.C_STANDARD_HEADERS:
            return True

        if value in self.CPP_STANDARD_HEADERS:
            return True

        if value.startswith("c") and (
            value[1:] in self.CPP_STANDARD_HEADERS
        ):
            return True

        return False

    @staticmethod
    def _is_local_include(
        include: str,
        project_root: Path,
    ) -> bool:
        """
        Determine whether an include resolves to a local project header.
        """

        normalized = include.replace(
            "\\",
            "/",
        )

        candidates = [
            project_root / normalized,
            project_root / "include" / normalized,
            project_root / "src" / normalized,
        ]

        for candidate in candidates:
            if candidate.is_file():
                return True

        return False

    def _resolve_dependency(
        self,
        include: str,
        declared: set[str],
    ) -> str | None:
        dependency = self._dependency_from_include(
            include
        )

        normalized_dependency = (
            self._normalize_dependency_name(
                dependency
            )
        )

        if normalized_dependency in declared:
            return normalized_dependency

        mappings = {
            "curl": "libcurl",
            "curl/curl.h": "libcurl",
            "openssl": "openssl",
            "openssl/ssl.h": "openssl",
            "openssl/crypto.h": "openssl",
            "boost": "boost",
            "boost/asio": "boost",
            "boost/filesystem": "boost",
            "fmt": "fmt",
            "nlohmann": "nlohmann-json",
            "nlohmann/json.hpp": "nlohmann-json",
            "spdlog": "spdlog",
            "sqlite3": "sqlite3",
            "sqlite3.h": "sqlite3",
            "yaml-cpp": "yaml-cpp",
            "grpc": "grpc",
            "protobuf": "protobuf",
            "opencv2": "opencv",
            "eigen3": "eigen",
            "catch2": "catch2",
            "gtest": "gtest",
            "gmock": "gmock",
            "zlib": "zlib",
            "zlib.h": "zlib",
        }

        mapped = mappings.get(
            normalized_dependency
        )

        if mapped and mapped in declared:
            return mapped

        root = normalized_dependency.split(
            "/",
            1,
        )[0]

        mapped = mappings.get(root)

        if mapped and mapped in declared:
            return mapped

        for declaration in declared:
            if (
                declaration.startswith(
                    normalized_dependency + "-"
                )
                or declaration.startswith(
                    normalized_dependency + "_"
                )
                or declaration.startswith(
                    normalized_dependency + "/"
                )
            ):
                return declaration

        return None

    @staticmethod
    def _dependency_from_include(
        include: str,
    ) -> str:
        value = include.strip()

        if not value:
            return ""

        return value.split(
            "/",
            1,
        )[0].lower()

    @staticmethod
    def _normalize_dependency_name(
        dependency: str,
    ) -> str:
        value = dependency.strip().lower()

        if value.endswith(".git"):
            value = value[:-4]

        return value

    def _parse_cmake(
        self,
        path: Path,
    ) -> set[str]:
        try:
            source = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return set()

        dependencies: set[str] = set()

        patterns = [
            re.compile(
                r"""
                find_package
                \s*\(
                \s*
                ([A-Za-z0-9_.+-]+)
                """,
                re.IGNORECASE | re.VERBOSE,
            ),
            re.compile(
                r"""
                pkg_check_modules
                \s*\(
                \s*
                [A-Za-z0-9_]+
                \s+
                ([A-Za-z0-9_.+-]+)
                """,
                re.IGNORECASE | re.VERBOSE,
            ),
        ]

        for pattern in patterns:
            for match in pattern.finditer(source):
                dependencies.add(
                    match.group(1)
                )

        return dependencies

    def _parse_conan_txt(
        self,
        path: Path,
    ) -> set[str]:
        try:
            source = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return set()

        dependencies: set[str] = set()

        in_requires = False

        for line in source.splitlines():
            stripped = line.strip()

            if stripped.lower() == "[requires]":
                in_requires = True
                continue

            if stripped.startswith("[") and stripped.endswith("]"):
                in_requires = False
                continue

            if not in_requires:
                continue

            if not stripped or stripped.startswith("#"):
                continue

            dependency = re.split(
                r"[/=<>!\s]",
                stripped,
                maxsplit=1,
            )[0].strip()

            if dependency:
                dependencies.add(
                    dependency
                )

        return dependencies

    def _parse_conan_py(
        self,
        path: Path,
    ) -> set[str]:
        try:
            source = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return set()

        dependencies: set[str] = set()

        patterns = [
            re.compile(
                r"""
                requires
                \s*=
                \s*
                \[
                ([^\]]*)
                \]
                """,
                re.IGNORECASE | re.VERBOSE | re.DOTALL,
            ),
            re.compile(
                r"""
                self\.requires
                \s*\(
                \s*
                ["']
                ([^"']+)
                ["']
                """,
                re.IGNORECASE | re.VERBOSE,
            ),
        ]

        for pattern in patterns:
            for match in pattern.finditer(source):
                value = match.group(1)

                if "," in value:
                    for item in re.findall(
                        r"""["']([^"']+)["']""",
                        value,
                    ):
                        dependencies.add(
                            item.split(
                                "/",
                                1,
                            )[0]
                        )
                else:
                    dependencies.add(
                        value.split(
                            "/",
                            1,
                        )[0]
                    )

        return dependencies

    def _parse_vcpkg(
        self,
        path: Path,
    ) -> set[str]:
        try:
            source = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )

            data = json.loads(source)
        except (
            OSError,
            json.JSONDecodeError,
        ):
            return set()

        dependencies: set[str] = set()

        for dependency in data.get(
            "dependencies",
            [],
        ):
            if isinstance(
                dependency,
                str,
            ):
                dependencies.add(
                    dependency
                )

            elif isinstance(
                dependency,
                dict,
            ):
                name = dependency.get(
                    "name"
                )

                if name:
                    dependencies.add(
                        str(name)
                    )

        return dependencies