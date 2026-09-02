from __future__ import annotations

import ast
import configparser
import importlib.metadata
import re
import tomllib
from pathlib import Path
from typing import Any


class DependencyAuditor:
    """
    Read-only dependency auditor for DevActive.

    The auditor compares dependencies actually used by a project
    against dependencies declared by its dependency manifests.

    Currently Python dependency auditing is implemented.

    The auditor does NOT:
        - install packages
        - modify source files
        - modify dependency manifests
        - modify the user's environment

    It only analyzes and reports findings.
    """

    IGNORED_DIRECTORIES = {
        ".git",
        ".venv",
        ".venv-1",
        "venv",
        "env",
        "__pycache__",
        "node_modules",
        ".next",
        "dist",
        "build",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".idea",
        ".vscode",
        "coverage",
        ".coverage",
        "target",
        "bin",
        "obj",
    }

    PYTHON_MANIFESTS = {
        "requirements.txt",
        "requirements-dev.txt",
        "requirements-test.txt",
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "Pipfile",
    }

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def audit(self) -> dict[str, Any]:
        """
        Run the dependency audit.
        """

        ecosystems = self._detect_ecosystems()

        results: list[dict[str, Any]] = []

        if "python" in ecosystems:
            results.append(self._audit_python())

        unsupported = sorted(
            ecosystem
            for ecosystem in ecosystems
            if ecosystem != "python"
        )

        for ecosystem in unsupported:
            results.append(
                {
                    "ecosystem": ecosystem,
                    "status": "SKIPPED",
                    "success": True,
                    "message": (
                        f"{ecosystem.title()} dependency auditing "
                        "is not implemented yet."
                    ),
                    "problems": [],
                }
            )

        if not results:
            return {
                "status": "SKIPPED",
                "success": True,
                "ecosystems": [],
                "summary": (
                    "No supported dependency ecosystem "
                    "was detected."
                ),
                "results": [],
                "problems": [],
            }

        problems: list[dict[str, Any]] = []

        for result in results:
            problems.extend(
                result.get("problems", [])
            )

        return {
            "status": (
                "ISSUES_FOUND"
                if problems
                else "PASS"
            ),
            "success": not problems,
            "ecosystems": sorted(ecosystems),
            "summary": self._build_summary(
                results,
                problems,
            ),
            "results": results,
            "problems": problems,
        }

    def _detect_ecosystems(self) -> set[str]:
        ecosystems: set[str] = set()

        if self._has_python_project():
            ecosystems.add("python")

        if self._exists_any(
            "package.json",
            "package-lock.json",
            "yarn.lock",
            "pnpm-lock.yaml",
        ):
            ecosystems.add("node")

        if self._exists_any(
            "go.mod",
            "go.sum",
        ):
            ecosystems.add("go")

        if self._exists_any(
            "Cargo.toml",
            "Cargo.lock",
        ):
            ecosystems.add("rust")

        if self._exists_any(
            "pom.xml",
            "build.gradle",
            "build.gradle.kts",
        ):
            ecosystems.add("jvm")

        if self._exists_any(
            "*.csproj",
            "*.fsproj",
            "*.vbproj",
        ):
            ecosystems.add("dotnet")

        if self._exists_any(
            "composer.json",
            "composer.lock",
        ):
            ecosystems.add("php")

        if self._exists_any(
            "Gemfile",
            "Gemfile.lock",
        ):
            ecosystems.add("ruby")

        return ecosystems

    def _has_python_project(self) -> bool:
        if self._exists_any(
            "requirements.txt",
            "requirements-dev.txt",
            "requirements-test.txt",
            "pyproject.toml",
            "setup.py",
            "setup.cfg",
            "Pipfile",
        ):
            return True

        return bool(self._python_files())

    def _exists_any(
        self,
        *patterns: str,
    ) -> bool:
        for pattern in patterns:
            if any(self.root.glob(pattern)):
                return True

        return False

    def _audit_python(self) -> dict[str, Any]:
        source_modules = self._collect_python_imports()

        declared = (
            self._collect_declared_python_dependencies()
        )

        installed = (
            self._installed_distributions()
        )

        missing_declarations: list[dict[str, Any]] = []
        unresolved_modules: list[str] = []

        for module in sorted(source_modules):
            distributions = (
                self._module_distributions(module)
            )

            if not distributions:
                if not self._is_local_module(module):
                    unresolved_modules.append(module)

                continue

            normalized_distributions = {
                self._normalize_name(
                    distribution
                )
                for distribution in distributions
            }

            if not (
                normalized_distributions
                & declared
            ):
                missing_declarations.append(
                    {
                        "module": module,
                        "distributions": distributions,
                        "installed": bool(
                            normalized_distributions
                            & installed
                        ),
                    }
                )

        problems: list[dict[str, Any]] = []

        for item in missing_declarations:
            if item["installed"]:
                message = (
                    f"Python module '{item['module']}' "
                    "is used by the project and appears to "
                    "be installed, but its distribution is not "
                    "declared in the project's dependency manifests."
                )
            else:
                message = (
                    f"Python module '{item['module']}' "
                    "is used by the project but its distribution "
                    "is not declared and does not appear to be installed."
                )

            problems.append(
                {
                    "type": "undeclared_dependency",
                    "module": item["module"],
                    "distributions": item["distributions"],
                    "installed": item["installed"],
                    "message": message,
                }
            )

        return {
            "ecosystem": "python",
            "status": (
                "ISSUES_FOUND"
                if problems
                else "PASS"
            ),
            "success": not problems,
            "source_modules": sorted(
                source_modules
            ),
            "declared_dependencies": sorted(
                declared
            ),
            "installed_distributions": sorted(
                installed
            ),
            "missing_declarations": (
                missing_declarations
            ),
            "unresolved_modules": (
                unresolved_modules
            ),
            "problems": problems,
        }

    def _python_files(self) -> list[Path]:
        files: list[Path] = []

        for path in self.root.rglob("*.py"):
            if any(
                part in self.IGNORED_DIRECTORIES
                for part in path.parts
            ):
                continue

            files.append(path)

        return files

    def _collect_python_imports(self) -> set[str]:
        modules: set[str] = set()

        for path in self._python_files():
            try:
                source = path.read_text(
                    encoding="utf-8"
                )

                tree = ast.parse(
                    source,
                    filename=str(path),
                )

            except (
                OSError,
                UnicodeDecodeError,
                SyntaxError,
            ):
                continue

            for node in ast.walk(tree):

                if isinstance(
                    node,
                    ast.Import,
                ):
                    for alias in node.names:
                        modules.add(
                            alias.name.split(".")[0]
                        )

                elif isinstance(
                    node,
                    ast.ImportFrom,
                ):
                    if (
                        node.level == 0
                        and node.module
                    ):
                        modules.add(
                            node.module.split(".")[0]
                        )

        return modules

    def _is_local_module(
        self,
        module: str,
    ) -> bool:
        parts = module.split(".")

        module_file = (
            self.root
            .joinpath(*parts)
            .with_suffix(".py")
        )

        package_directory = (
            self.root.joinpath(*parts)
        )

        package_init = (
            package_directory / "__init__.py"
        )

        return (
            module_file.is_file()
            or package_init.is_file()
            or package_directory.is_dir()
        )

    def _module_distributions(
        self,
        module: str,
    ) -> list[str]:
        if self._is_local_module(module):
            return []

        try:
            mapping = (
                importlib.metadata
                .packages_distributions()
            )

            distributions = mapping.get(
                module,
                [],
            )

            return sorted(
                set(distributions)
            )

        except Exception:
            return []

    def _installed_distributions(self) -> set[str]:
        try:
            distributions = (
                importlib.metadata.distributions()
            )

            names: set[str] = set()

            for distribution in distributions:
                name = distribution.metadata.get(
                    "Name"
                )

                if name:
                    names.add(
                        self._normalize_name(name)
                    )

            return names

        except Exception:
            return set()

    def _collect_declared_python_dependencies(
        self,
    ) -> set[str]:
        declared: set[str] = set()

        for filename in (
            "requirements.txt",
            "requirements-dev.txt",
            "requirements-test.txt",
        ):
            path = self.root / filename

            if path.is_file():
                declared.update(
                    self._parse_requirements_file(
                        path
                    )
                )

        pyproject = (
            self.root / "pyproject.toml"
        )

        if pyproject.is_file():
            declared.update(
                self._parse_pyproject(
                    pyproject
                )
            )

        setup_cfg = (
            self.root / "setup.cfg"
        )

        if setup_cfg.is_file():
            declared.update(
                self._parse_setup_cfg(
                    setup_cfg
                )
            )

        return declared

    def _parse_requirements_file(
        self,
        path: Path,
    ) -> set[str]:
        dependencies: set[str] = set()

        try:
            text = path.read_text(
                encoding="utf-8-sig"
            )

        except (
            OSError,
            UnicodeDecodeError,
        ):
            return dependencies

        for line in text.splitlines():
            line = line.strip()

            if not line:
                continue

            if line.startswith("#"):
                continue

            if line.startswith(
                (
                    "-r ",
                    "--requirement ",
                    "-c ",
                    "--constraint ",
                    "--extra-index-url ",
                    "--index-url ",
                    "--find-links ",
                    "--trusted-host ",
                )
            ):
                continue

            line = line.split(
                " #",
                1,
            )[0].strip()

            dependency = (
                self._dependency_name(line)
            )

            if dependency:
                dependencies.add(
                    dependency
                )

        return dependencies

    def _parse_pyproject(
        self,
        path: Path,
    ) -> set[str]:
        dependencies: set[str] = set()

        try:
            with path.open(
                "rb"
            ) as file:
                data = tomllib.load(file)

        except (
            OSError,
            tomllib.TOMLDecodeError,
        ):
            return dependencies

        project = data.get(
            "project",
            {},
        )

        if not isinstance(
            project,
            dict,
        ):
            return dependencies

        for dependency in project.get(
            "dependencies",
            [],
        ):
            name = (
                self._dependency_name(
                    dependency
                )
            )

            if name:
                dependencies.add(name)

        optional_dependencies = (
            project.get(
                "optional-dependencies",
                {},
            )
        )

        if isinstance(
            optional_dependencies,
            dict,
        ):
            for dependency_group in (
                optional_dependencies.values()
            ):
                if not isinstance(
                    dependency_group,
                    list,
                ):
                    continue

                for dependency in (
                    dependency_group
                ):
                    name = (
                        self._dependency_name(
                            dependency
                        )
                    )

                    if name:
                        dependencies.add(name)

        return dependencies

    def _parse_setup_cfg(
        self,
        path: Path,
    ) -> set[str]:
        dependencies: set[str] = set()

        parser = configparser.ConfigParser()

        try:
            parser.read(
                path,
                encoding="utf-8",
            )

        except (
            OSError,
            configparser.Error,
        ):
            return dependencies

        if not parser.has_section(
            "options"
        ):
            return dependencies

        if not parser.has_option(
            "options",
            "install_requires",
        ):
            return dependencies

        raw = parser.get(
            "options",
            "install_requires",
        )

        for line in raw.splitlines():
            name = (
                self._dependency_name(
                    line
                )
            )

            if name:
                dependencies.add(name)

        return dependencies

    def _dependency_name(
        self,
        dependency: Any,
    ) -> str | None:
        if not isinstance(
            dependency,
            str,
        ):
            return None

        dependency = dependency.strip()

        if not dependency:
            return None

        if dependency.startswith(
            (
                "-",
                "git+",
                "http://",
                "https://",
            )
        ):
            return None

        match = re.match(
            r"^([A-Za-z0-9][A-Za-z0-9._-]*)",
            dependency,
        )

        if not match:
            return None

        return self._normalize_name(
            match.group(1)
        )

    @staticmethod
    def _normalize_name(
        name: str,
    ) -> str:
        return re.sub(
            r"[-_.]+",
            "-",
            name,
        ).lower()

    def _build_summary(
        self,
        results: list[dict[str, Any]],
        problems: list[dict[str, Any]],
    ) -> str:
        ecosystems = ", ".join(
            result["ecosystem"]
            for result in results
        )

        if not problems:
            return (
                "Dependency audit completed "
                f"successfully for: {ecosystems}."
            )

        return (
            "Dependency audit found "
            f"{len(problems)} potential issue(s) "
            f"across: {ecosystems}."
        )


dependency_auditor = DependencyAuditor