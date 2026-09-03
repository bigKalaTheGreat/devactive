from __future__ import annotations

import ast
import configparser
import importlib.metadata
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class PythonDependencyAuditor(DependencyAuditorBase):
    """
    Dependency auditor for Python projects.

    This implementation is project-agnostic.

    Python manifests are discovered by the generic ManifestDiscovery
    layer and supplied through the base auditor contract.

    It does not install or modify anything.
    """

    ecosystem = "python"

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
        ".gradle",
        ".cargo",
        ".tox",
        ".eggs",
    }

    PYTHON_MANIFESTS = {
        "requirements.txt",
        "requirements-dev.txt",
        "requirements-test.txt",
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "Pipfile",
        "Pipfile.lock",
    }

    def audit(self) -> dict[str, Any]:
        source_modules = self._collect_python_imports()

        declared = (
            self._collect_declared_python_dependencies()
        )

        installed = (
            self._installed_distributions()
        )

        stdlib_modules = (
            self._standard_library_modules()
        )

        external_modules: set[str] = set()
        unresolved_modules: set[str] = set()
        missing_declarations: list[dict[str, Any]] = []

        for module in sorted(source_modules):
            if module in stdlib_modules:
                continue

            if self._is_local_module(module):
                continue

            distributions = self._module_distributions(module)

            if not distributions:
                unresolved_modules.add(module)
                continue

            normalized = {
                self._normalize_name(name)
                for name in distributions
            }

            external_modules.add(module)

            declared_match = normalized & declared

            if declared_match:
                continue

            installed_match = normalized & installed

            missing_declarations.append(
                {
                    "module": module,
                    "distributions": distributions,
                    "installed": bool(installed_match),
                    "candidate_distributions": sorted(
                        normalized
                    ),
                }
            )

        problems: list[dict[str, Any]] = []

        for item in missing_declarations:
            distributions = item["distributions"]

            if len(distributions) == 1:
                message = (
                    f"Python module '{item['module']}' "
                    f"appears to come from '{distributions[0]}', "
                    "but that distribution is not declared "
                    "in the project's dependency manifests."
                )

                problem_type = "undeclared_dependency"

            else:
                message = (
                    f"Python module '{item['module']}' "
                    "has multiple possible distributions "
                    "and is not declared in the project's "
                    "dependency manifests."
                )

                problem_type = "ambiguous_dependency"

            problems.append(
                {
                    "type": problem_type,
                    "module": item["module"],
                    "distributions": distributions,
                    "installed": item["installed"],
                    "message": message,
                }
            )

        if problems:
            status = "ISSUES_FOUND"
            success = False
            summary = (
                f"Python dependency audit found "
                f"{len(problems)} potential issue(s)."
            )
        else:
            status = "PASS"
            success = True
            summary = (
                "Python dependency audit completed "
                "without detecting undeclared dependencies."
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
                for manifest in self.manifests
            ],
            source_modules=sorted(
                source_modules
            ),
            external_modules=sorted(
                external_modules
            ),
            declared_dependencies=sorted(
                declared
            ),
            installed_distributions=sorted(
                installed
            ),
            missing_declarations=(
                missing_declarations
            ),
            unresolved_modules=sorted(
                unresolved_modules
            ),
            problems=problems,
        )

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

    def _standard_library_modules(self) -> set[str]:
        modules = set(
            getattr(
                sys,
                "stdlib_module_names",
                set(),
            )
        )

        return {
            module.split(".")[0]
            for module in modules
        }

    def _is_local_module(
        self,
        module: str,
    ) -> bool:
        """
        Determine whether a module belongs to the project.

        The repository may contain Python applications below the
        repository root, such as:

            backend/app/
            frontend/
            services/api/

        Therefore we search for the module below Python source
        directories rather than assuming it exists directly beneath
        self.root.
        """

        parts = module.split(".")

        for source_root in self._python_source_roots():
            module_file = (
                source_root
                .joinpath(*parts)
                .with_suffix(".py")
            )

            package_directory = (
                source_root.joinpath(*parts)
            )

            package_init = (
                package_directory / "__init__.py"
            )

            if (
                module_file.is_file()
                or package_init.is_file()
                or package_directory.is_dir()
            ):
                return True

        return False

    def _python_source_roots(self) -> list[Path]:
        """
        Discover directories that can act as Python import roots.

        Examples:

            repository/
                backend/
                    app/

        or:

            repository/
                src/
                    package/

        or simply:

            repository/
                app/
        """

        roots: set[Path] = {
            self.root
        }

        for path in self._python_files():
            roots.add(path.parent)

            for parent in path.parents:
                if parent == self.root:
                    break

                if (
                    (parent / "__init__.py").is_file()
                ):
                    continue

                roots.add(parent)

        preferred_names = {
            "src",
            "app",
            "backend",
            "server",
            "api",
            "services",
        }

        for path in self.root.rglob("*"):
            if not path.is_dir():
                continue

            if any(
                part in self.IGNORED_DIRECTORIES
                for part in path.parts
            ):
                continue

            if path.name.lower() in preferred_names:
                roots.add(path)

        return sorted(
            roots,
            key=lambda path: (
                len(path.parts),
                str(path).lower(),
            ),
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

    def _installed_distributions(
        self,
    ) -> set[str]:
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
        """
        Collect dependencies from every Python manifest discovered
        anywhere inside the repository.

        The generic ManifestDiscovery layer decides which files are
        manifests. This method only interprets Python manifests.
        """

        declared: set[str] = set()

        for manifest in self.manifests:
            if manifest.ecosystem != "python":
                continue

            path = manifest.path

            if not path.is_file():
                continue

            if path.name in {
                "requirements.txt",
                "requirements-dev.txt",
                "requirements-test.txt",
            }:
                declared.update(
                    self._parse_requirements_file(path)
                )

            elif path.name == "pyproject.toml":
                declared.update(
                    self._parse_pyproject(path)
                )

            elif path.name == "setup.cfg":
                declared.update(
                    self._parse_setup_cfg(path)
                )

            elif path.name == "setup.py":
                declared.update(
                    self._parse_setup_py(path)
                )

            elif path.name == "Pipfile":
                declared.update(
                    self._parse_pipfile(path)
                )

            elif path.name == "Pipfile.lock":
                declared.update(
                    self._parse_pipfile_lock(path)
                )

        return declared

    def _parse_requirements_file(
        self,
        path: Path,
    ) -> set[str]:
        dependencies: set[str] = set()

        try:
            raw = path.read_bytes()
        except OSError:
            return dependencies

        text: str | None = None

        for encoding in (
            "utf-8-sig",
            "utf-16",
            "utf-32",
            "latin-1",
        ):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue

        if text is None:
            text = raw.decode(
                "utf-8",
                errors="replace",
            )

        logical_lines: list[str] = []
        current = ""

        for raw_line in text.splitlines():
            line = raw_line.strip()

            if not line:
                continue

            if line.endswith("\\"):
                current += (
                    line[:-1].rstrip()
                    + " "
                )
                continue

            current += line
            logical_lines.append(current)
            current = ""

        if current:
            logical_lines.append(current)

        for line in logical_lines:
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
                    "--no-index",
                    "--pre",
                    "--upgrade",
                    "--upgrade-strategy",
                    "--use-pep517",
                    "--no-use-pep517",
                )
            ):
                continue

            if line.startswith(
                (
                    "-e ",
                    "--editable ",
                    "git+",
                    "hg+",
                    "svn+",
                    "bzr+",
                    "http://",
                    "https://",
                )
            ):
                continue

            line = re.split(
                r"\s+#",
                line,
                maxsplit=1,
            )[0].strip()

            if not line:
                continue

            dependency = self._dependency_name(
                line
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
            with path.open("rb") as file:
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
            name = self._dependency_name(
                dependency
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
            for group in (
                optional_dependencies.values()
            ):
                if not isinstance(
                    group,
                    list,
                ):
                    continue

                for dependency in group:
                    name = self._dependency_name(
                        dependency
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
            name = self._dependency_name(
                line
            )

            if name:
                dependencies.add(name)

        return dependencies

    def _parse_setup_py(
        self,
        path: Path,
    ) -> set[str]:
        """
        Extract simple install_requires declarations from setup.py.

        This intentionally avoids executing setup.py because dependency
        auditing must remain safe and read-only.
        """

        dependencies: set[str] = set()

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
            return dependencies

        for node in ast.walk(tree):
            if not isinstance(
                node,
                ast.Call,
            ):
                continue

            if not isinstance(
                node.func,
                ast.Name,
            ):
                continue

            if node.func.id != "setup":
                continue

            for keyword in node.keywords:
                if keyword.arg != "install_requires":
                    continue

                if not isinstance(
                    keyword.value,
                    (ast.List, ast.Tuple),
                ):
                    continue

                for element in keyword.value.elts:
                    if not isinstance(
                        element,
                        ast.Constant,
                    ):
                        continue

                    if not isinstance(
                        element.value,
                        str,
                    ):
                        continue

                    name = self._dependency_name(
                        element.value
                    )

                    if name:
                        dependencies.add(name)

        return dependencies

    def _parse_pipfile(
        self,
        path: Path,
    ) -> set[str]:
        """
        Parse dependencies from a Pipfile.

        Pipfile is TOML-compatible for the dependency sections
        relevant to auditing.
        """

        dependencies: set[str] = set()

        try:
            with path.open("rb") as file:
                data = tomllib.load(file)

        except (
            OSError,
            tomllib.TOMLDecodeError,
        ):
            return dependencies

        for section_name in (
            "packages",
            "dev-packages",
        ):
            section = data.get(
                section_name,
                {},
            )

            if not isinstance(
                section,
                dict,
            ):
                continue

            for name in section:
                dependency = self._dependency_name(
                    name
                )

                if dependency:
                    dependencies.add(
                        dependency
                    )

        return dependencies

    def _parse_pipfile_lock(
        self,
        path: Path,
    ) -> set[str]:
        """
        Parse top-level package names from Pipfile.lock.
        """

        dependencies: set[str] = set()

        try:
            with path.open(
                "r",
                encoding="utf-8",
            ) as file:
                import json

                data = json.load(file)

        except (
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ):
            return dependencies

        for section_name in (
            "default",
            "develop",
        ):
            section = data.get(
                section_name,
                {},
            )

            if not isinstance(
                section,
                dict,
            ):
                continue

            for name in section:
                dependency = self._dependency_name(
                    name
                )

                if dependency:
                    dependencies.add(
                        dependency
                    )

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