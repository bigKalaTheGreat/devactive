from __future__ import annotations

import os
from pathlib import Path
import re


class ProjectTool:
    """
    Allows DevActive to inspect and modify the user's project files.

    The tool is project-agnostic and language-agnostic.

    It does not assume that a project uses a particular:
        - programming language
        - frontend framework
        - backend framework
        - database
        - build system

    Project context is request-aware so that DevActive sends the AI
    the files most relevant to the user's request.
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

    ANALYZABLE_EXTENSIONS = {
        # Python
        ".py",

        # JavaScript / TypeScript
        ".js",
        ".jsx",
        ".ts",
        ".tsx",

        # Go
        ".go",

        # Rust
        ".rs",

        # JVM
        ".java",
        ".kt",
        ".kts",
        ".scala",

        # C family
        ".c",
        ".cpp",
        ".h",
        ".hpp",
        ".cs",

        # Other languages
        ".php",
        ".rb",
        ".swift",
        ".dart",
        ".perl",

        # Data / database
        ".sql",

        # Configuration
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".conf",

        # Web
        ".html",
        ".css",
        ".scss",

        # Documentation
        ".md",

        # Environment/configuration files
        ".env",
    }

    IMPORTANT_FILENAMES = {
        # Python
        "pyproject.toml",
        "requirements.txt",
        "pytest.ini",
        "setup.py",
        "setup.cfg",

        # JavaScript / TypeScript
        "package.json",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "tsconfig.json",

        # Go
        "go.mod",
        "go.sum",

        # Rust
        "cargo.toml",
        "cargo.lock",

        # Java
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "settings.gradle",
        "settings.gradle.kts",

        # Docker
        "dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",

        # Git
        ".gitignore",

        # Database / migrations
        "alembic.ini",

        # Common application configuration
        "config.json",
        "config.yaml",
        "config.yml",
        "config.toml",
    }

    PRIORITY_DIRECTORIES = {
        "frontend",
        "backend",
        "src",
        "app",
        "api",
        "server",
        "client",
        "web",
        "cmd",
        "internal",
        "pkg",
        "components",
        "pages",
        "routes",
        "services",
        "models",
        "database",
        "migrations",
        "alembic",
    }

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    # =========================================================
    # PROJECT DISCOVERY
    # =========================================================

    def list_files(self) -> list[str]:
        """
        Return project files while skipping generated,
        dependency, cache, and build directories.

        Paths are always returned using forward slashes so that
        Windows and Unix projects behave consistently.
        """

        files: list[str] = []

        for current_root, directories, filenames in os.walk(self.root):

            directories[:] = [
                directory
                for directory in directories
                if directory not in self.IGNORED_DIRECTORIES
            ]

            current_path = Path(current_root)

            for filename in filenames:

                file_path = current_path / filename

                try:
                    relative_path = file_path.relative_to(
                        self.root
                    )
                except ValueError:
                    continue

                normalized = str(
                    relative_path
                ).replace("\\", "/")

                files.append(normalized)

        return sorted(files)

    # =========================================================
    # PROJECT SEARCH
    # =========================================================

    def search(
        self,
        query: str,
    ) -> list[str]:
        """
        Search project files for a text string.
        """

        query = query.lower().strip()

        if not query:
            return []

        matches: list[str] = []

        for relative_path in self.list_files():

            file_path = self.root / Path(relative_path)

            try:
                content = file_path.read_text(
                    encoding="utf-8",
                    errors="ignore",
                )
            except Exception:
                continue

            if query in content.lower():
                matches.append(relative_path)

        return matches

    # =========================================================
    # PATH SAFETY
    # =========================================================

    def _resolve_safe_path(
        self,
        relative_path: str,
    ) -> Path:
        """
        Resolve a project-relative path and prevent path traversal.
        """

        if not relative_path:
            raise ValueError(
                "File path cannot be empty."
            )

        relative_path = (
            relative_path
            .replace("\\", "/")
            .strip()
        )

        if not relative_path:
            raise ValueError(
                "File path cannot be empty."
            )

        # Reject Windows absolute paths.
        if len(relative_path) >= 2:
            if relative_path[1] == ":":
                raise ValueError(
                    "Absolute Windows paths are not allowed."
                )

        # Reject Unix absolute paths.
        if relative_path.startswith("/"):
            raise ValueError(
                "Absolute paths are not allowed."
            )

        # Reject traversal before resolving.
        parts = Path(relative_path).parts

        if ".." in parts:
            raise ValueError(
                "Path traversal is not allowed."
            )

        file_path = (
            self.root / relative_path
        ).resolve()

        try:
            file_path.relative_to(
                self.root
            )
        except ValueError as exc:
            raise ValueError(
                "Access outside the project directory "
                "is not allowed."
            ) from exc

        return file_path

    # =========================================================
    # FILE READING
    # =========================================================

    def read_file(
        self,
        relative_path: str,
    ) -> str | None:
        """
        Read a single project file safely.
        """

        file_path = self._resolve_safe_path(
            relative_path
        )

        if not file_path.exists():
            return None

        if not file_path.is_file():
            return None

        try:
            return file_path.read_text(
                encoding="utf-8",
                errors="ignore",
            )

        except Exception as exc:
            raise RuntimeError(
                f"Could not read file: {exc}"
            ) from exc

    # =========================================================
    # FILE WRITING
    # =========================================================

    def write_file(
        self,
        relative_path: str,
        content: str,
    ) -> str:
        """
        Write content to a project file safely.

        Existing files are overwritten.
        Missing parent directories are created automatically.
        """

        if content is None:
            raise ValueError(
                "File content cannot be None."
            )

        file_path = self._resolve_safe_path(
            relative_path
        )

        if (
            file_path.exists()
            and not file_path.is_file()
        ):
            raise ValueError(
                f"Target path is not a file: "
                f"{relative_path}"
            )

        file_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        try:
            file_path.write_text(
                content,
                encoding="utf-8",
            )

        except Exception as exc:
            raise RuntimeError(
                f"Could not write file: {exc}"
            ) from exc

        return relative_path

    # =========================================================
    # FILE CREATION
    # =========================================================

    def create_file(
        self,
        relative_path: str,
        content: str,
    ) -> str:
        """
        Create a new project file.

        Existing files are not overwritten.
        """

        file_path = self._resolve_safe_path(
            relative_path
        )

        if file_path.exists():
            raise FileExistsError(
                f"File already exists: "
                f"{relative_path}"
            )

        file_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        try:
            file_path.write_text(
                content,
                encoding="utf-8",
            )

        except Exception as exc:
            raise RuntimeError(
                f"Could not create file: "
                f"{exc}"
            ) from exc

        return relative_path

    # =========================================================
    # FILE DELETION
    # =========================================================

    def delete_file(
        self,
        relative_path: str,
    ) -> str:
        """
        Delete a project file safely.
        """

        file_path = self._resolve_safe_path(
            relative_path
        )

        if not file_path.exists():
            raise FileNotFoundError(
                f"File not found: "
                f"{relative_path}"
            )

        if not file_path.is_file():
            raise ValueError(
                f"Target path is not a file: "
                f"{relative_path}"
            )

        try:
            file_path.unlink()

        except Exception as exc:
            raise RuntimeError(
                f"Could not delete file: "
                f"{exc}"
            ) from exc

        return relative_path

    # =========================================================
    # ANALYZABLE FILES
    # =========================================================

    def get_analyzable_files(self) -> list[str]:
        """
        Return source and configuration files suitable
        for project analysis.
        """

        files: list[str] = []

        for relative_path in self.list_files():

            path = Path(relative_path)

            filename = path.name.lower()
            suffix = path.suffix.lower()

            if (
                suffix in self.ANALYZABLE_EXTENSIONS
                or filename in self.IMPORTANT_FILENAMES
            ):
                files.append(relative_path)

        return sorted(files)

    # =========================================================
    # REQUEST RELEVANCE
    # =========================================================

    def _score_file(
        self,
        relative_path: str,
        request: str,
    ) -> int:
        """
        Give a relevance score to a project file.

        Higher score means the file is more likely to be
        relevant to the user's request.

        The scoring is project-aware but language-agnostic.
        """

        path = Path(relative_path)

        normalized_path = (
            relative_path
            .replace("\\", "/")
            .lower()
        )

        filename = path.name.lower()
        request_text = request.lower().strip()

        score = 0

        # =========================================================
        # REQUEST TYPE
        # =========================================================

        fix_terms = {
            "fix",
            "repair",
            "correct",
            "resolve",
            "broken",
            "bug",
            "bugs",
            "issue",
            "issues",
            "problem",
            "problems",
            "failing",
            "failure",
            "error",
            "errors",
        }

        analysis_terms = {
            "debug",
            "analyze",
            "analyse",
            "review",
            "inspect",
            "wrong",
            "failing",
        }

        # =========================================================
        # EXPLICIT DIRECTORY REQUEST
        # =========================================================

        for directory in self.PRIORITY_DIRECTORIES:
            directory_lower = directory.lower()

            if (
                directory_lower in request_text
                and (
                    normalized_path.startswith(
                        f"{directory_lower}/"
                    )
                    or f"/{directory_lower}/" in normalized_path
                    or f"/{directory_lower}" == normalized_path
                )
            ):
                score += 100

        # =========================================================
        # FRONTEND REQUEST
        # =========================================================

        frontend_terms = {
            "frontend",
            "front end",
            "ui",
            "user interface",
            "client",
            "web app",
            "website",
            "nextjs",
            "next.js",
            "react",
            "vue",
            "angular",
            "svelte",
            "component",
            "components",
            "page",
            "pages",
        }

        frontend_requested = any(
            term in request_text
            for term in frontend_terms
        )

        if frontend_requested:

            if (
                normalized_path.startswith("frontend/")
                or "/frontend/" in normalized_path
            ):
                score += 150

            if any(
                directory in normalized_path.split("/")
                for directory in {
                    "components",
                    "pages",
                    "client",
                    "web",
                }
            ):
                score += 40

            if path.suffix.lower() in {
                ".js",
                ".jsx",
                ".ts",
                ".tsx",
                ".html",
                ".css",
                ".scss",
            }:
                score += 20

            if filename in {
                "package.json",
                "tsconfig.json",
                "next.config.js",
                "next.config.ts",
                "vite.config.js",
                "vite.config.ts",
            }:
                score += 50

        # =========================================================
        # BACKEND REQUEST
        # =========================================================

        backend_terms = {
            "backend",
            "back end",
            "server",
            "api",
            "endpoint",
            "database",
            "db",
            "service",
            "services",
        }

        backend_requested = any(
            term in request_text
            for term in backend_terms
        )

        if backend_requested:

            if (
                normalized_path.startswith("backend/")
                or "/backend/" in normalized_path
            ):
                score += 150

            if any(
                directory in normalized_path.split("/")
                for directory in {
                    "server",
                    "api",
                    "services",
                    "database",
                    "db",
                    "routes",
                    "models",
                }
            ):
                score += 40

        # =========================================================
        # DATABASE / MIGRATION REQUEST
        # =========================================================

        migration_terms = {
            "migration",
            "migrations",
            "alembic",
            "database migration",
            "schema migration",
        }

        migration_requested = any(
            term in request_text
            for term in migration_terms
        )

        if migration_requested:

            if (
                "/alembic/" in normalized_path
                or normalized_path.startswith("alembic/")
            ):
                score += 200

            if (
                "migration" in normalized_path
                or "migrations" in normalized_path
            ):
                score += 150

            if filename == "alembic.ini":
                score += 100

        # =========================================================
        # AUTHENTICATION / SECURITY REQUEST
        # =========================================================

        security_terms = {
            "authentication",
            "authenticate",
            "authorization",
            "authorize",
            "login",
            "logout",
            "password",
            "jwt",
            "token",
            "security",
            "permission",
            "permissions",
            "role",
            "roles",
        }

        security_requested = any(
            term in request_text
            for term in security_terms
        )

        if security_requested:

            security_path_terms = {
                "auth",
                "security",
                "permission",
                "permissions",
                "middleware",
                "login",
                "jwt",
                "token",
            }

            if any(
                term in normalized_path
                for term in security_path_terms
            ):
                score += 140

        # =========================================================
        # BUILD / DEPENDENCY REQUEST
        # =========================================================

        build_terms = {
            "build",
            "compile",
            "dependency",
            "dependencies",
            "package",
            "packages",
            "install",
        }

        if any(
            term in request_text
            for term in build_terms
        ):

            build_files = {
                "package.json",
                "package-lock.json",
                "requirements.txt",
                "pyproject.toml",
                "go.mod",
                "go.sum",
                "cargo.toml",
                "cargo.lock",
                "pom.xml",
                "build.gradle",
                "build.gradle.kts",
            }

            if filename in build_files:
                score += 120

        # =========================================================
        # API REQUEST
        # =========================================================

        if any(
            term in request_text
            for term in {
                "api",
                "endpoint",
                "route",
                "routes",
            }
        ):

            if any(
                directory in normalized_path.split("/")
                for directory in {
                    "api",
                    "routes",
                    "handlers",
                    "controllers",
                    "endpoints",
                }
            ):
                score += 100

        # =========================================================
        # DATABASE REQUEST
        # =========================================================

        if any(
            term in request_text
            for term in {
                "database",
                "db",
                "sql",
                "postgres",
                "postgresql",
                "mysql",
                "mongodb",
            }
        ):

            if any(
                directory in normalized_path.split("/")
                for directory in {
                    "database",
                    "db",
                    "models",
                    "migrations",
                }
            ):
                score += 100

            if path.suffix.lower() == ".sql":
                score += 80

        # =========================================================
        # EXPLICIT FILE NAME / PATH MATCHING
        # =========================================================

        request_tokens = {
            token
            for token in re.findall(
                r"[a-zA-Z0-9_.-]+",
                request_text,
            )
            if len(token) >= 3
        }

        path_tokens = {
            token
            for token in re.findall(
                r"[a-zA-Z0-9_.-]+",
                normalized_path,
            )
            if len(token) >= 3
        }

        for token in request_tokens:
            if token in path_tokens:
                score += 30

            elif token in filename:
                score += 50

        # =========================================================
        # SOURCE FILE BONUS
        # =========================================================

        if path.suffix.lower() in self.ANALYZABLE_EXTENSIONS:
            score += 5

        # =========================================================
        # CONFIGURATION FILE BONUS
        # =========================================================

        if filename in {
            "package.json",
            "tsconfig.json",
            "pyproject.toml",
            "requirements.txt",
            "go.mod",
            "cargo.toml",
            "pom.xml",
            "docker-compose.yml",
            "docker-compose.yaml",
        }:
            score += 15

        # =========================================================
        # GENERIC APPLICATION DIRECTORY BONUS
        # =========================================================

        path_parts = set(
            normalized_path.split("/")
        )

        score += sum(
            3
            for directory in self.PRIORITY_DIRECTORIES
            if directory.lower() in path_parts
        )

        # =========================================================
        # REQUEST ACTION BONUS
        # =========================================================

        if any(
            term in request_text
            for term in fix_terms
        ):
            if path.suffix.lower() in {
                ".py",
                ".js",
                ".jsx",
                ".ts",
                ".tsx",
                ".go",
                ".rs",
                ".java",
                ".kt",
                ".c",
                ".cpp",
                ".cs",
                ".php",
                ".rb",
                ".swift",
            }:
                score += 10

        if any(
            term in request_text
            for term in analysis_terms
        ):
            score += 2

        return score

    def get_relevant_files(
        self,
        request: str = "",
        max_files: int = 30,
    ) -> list[str]:
        """
        Return the most relevant project files for a request.

        Files are ranked by relevance instead of simply taking
        the first N files alphabetically.
        """

        files = self.get_analyzable_files()

        if not files:
            return []

        scored = [
            (
                self._score_file(
                    relative_path,
                    request,
                ),
                relative_path,
            )
            for relative_path in files
        ]

        scored.sort(
            key=lambda item: (
                -item[0],
                item[1],
            )
        )

        return [
            relative_path
            for _, relative_path in scored[:max_files]
        ]

    # =========================================================
    # PROJECT CONTEXT
    # =========================================================

    def collect_project_context(
        self,
        max_files: int = 30,
        max_chars_per_file: int = 12000,
        request: str = "",
    ) -> str:
        """
        Collect relevant project files for AI analysis.

        Files are selected according to the user's request.

        Example:

            request="fix the frontend"

        prioritizes frontend source and configuration.

        Example:

            request="fix the Alembic migration"

        prioritizes Alembic configuration and migration files.

        Example:

            request="fix my Go backend"

        prioritizes Go backend source and configuration.

        The implementation remains language-agnostic.
        """

        relevant_files = self.get_relevant_files(
            request=request,
            max_files=max_files,
        )

        context_parts: list[str] = []

        for relative_path in relevant_files:

            content = self.read_file(
                relative_path
            )

            if content is None:
                continue

            if len(content) > max_chars_per_file:
                content = (
                    content[:max_chars_per_file]
                    + "\n\n"
                    + "[FILE TRUNCATED]"
                )

            context_parts.append(
                f"""
===== FILE: {relative_path} =====

{content}
"""
            )

        return "\n".join(
            context_parts
        )


# =============================================================
# PROJECT ROOT DISCOVERY
# =============================================================

PROJECT_ROOT_MARKERS = {
    ".git",
    "pyproject.toml",
    "requirements.txt",
    "package.json",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "composer.json",
    "Gemfile",
    "mix.exs",
    "pubspec.yaml",
}


def discover_project_root(
    start_path: str | Path | None = None,
) -> Path:
    """
    Discover the user's project root.

    Git repository roots are preferred over nested language/package
    markers. This allows projects such as:

        project/
        ├── .git/
        ├── backend/
        │   └── requirements.txt
        └── frontend/
            └── package.json

    to correctly resolve to:

        project/

    If no Git repository is found, recognized project markers are
    used as a fallback.
    """

    if start_path is None:
        current = Path.cwd().resolve()
    else:
        current = Path(start_path).resolve()

    if current.is_file():
        current = current.parent

    candidates = [
        current,
        *current.parents,
    ]

    # ---------------------------------------------------------
    # 1. Prefer Git repository root.
    # ---------------------------------------------------------

    for candidate in candidates:

        if (candidate / ".git").exists():
            return candidate

    # ---------------------------------------------------------
    # 2. Fall back to recognized project markers.
    # ---------------------------------------------------------

    for candidate in candidates:

        for marker in PROJECT_ROOT_MARKERS:

            marker_path = candidate / marker

            if marker_path.exists():
                return candidate

    # ---------------------------------------------------------
    # 3. No recognizable project structure.
    # ---------------------------------------------------------

    return current

# =============================================================
# GLOBAL PROJECT TOOL
# =============================================================

project_tool = ProjectTool(
    discover_project_root()
)