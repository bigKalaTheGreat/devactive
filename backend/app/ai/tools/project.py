from pathlib import Path
import os


class ProjectTool:
    """
    Allows DevActive to inspect and modify the user's project files.

    The tool is project-agnostic. It does not assume that the project
    contains a specific framework, language, frontend, or backend.
    """

    IGNORED_DIRECTORIES = {
        ".git",
        ".venv",
        ".venv-1",
        "venv",
        "__pycache__",
        "node_modules",
        ".next",
        "dist",
        "build",
        ".pytest_cache",
        ".mypy_cache",
    }

    ANALYZABLE_EXTENSIONS = {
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
        ".h",
        ".hpp",
        ".cs",
        ".php",
        ".rb",
        ".swift",
        ".sql",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".md",
        ".html",
        ".css",
        ".scss",
        ".env",
    }

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    # =========================================================
    # PROJECT DISCOVERY
    # =========================================================

    def list_files(self) -> list[str]:
        """
        Return project files while skipping ignored directories.
        """

        files = []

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
                    relative_path = file_path.relative_to(self.root)
                except ValueError:
                    continue

                files.append(str(relative_path))

        return sorted(files)

    def search(self, query: str) -> list[str]:
        """
        Search project files for a text string.
        """

        query = query.lower().strip()

        if not query:
            return []

        matches = []

        for relative_path in self.list_files():
            file_path = self.root / relative_path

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

    def _resolve_safe_path(self, relative_path: str) -> Path:
        """
        Resolve a project-relative path and prevent path traversal.
        """

        if not relative_path:
            raise ValueError("File path cannot be empty.")

        relative_path = relative_path.replace("\\", "/").strip()

        if not relative_path:
            raise ValueError("File path cannot be empty.")

        file_path = (
            self.root / relative_path
        ).resolve()

        try:
            file_path.relative_to(self.root)
        except ValueError as exc:
            raise ValueError(
                "Access outside the project directory is not allowed."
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

        if file_path.exists() and not file_path.is_file():
            raise ValueError(
                f"Target path is not a file: {relative_path}"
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
                f"File already exists: {relative_path}"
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
                f"Could not create file: {exc}"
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
                f"File not found: {relative_path}"
            )

        if not file_path.is_file():
            raise ValueError(
                f"Target path is not a file: {relative_path}"
            )

        try:
            file_path.unlink()
        except Exception as exc:
            raise RuntimeError(
                f"Could not delete file: {exc}"
            ) from exc

        return relative_path

    # =========================================================
    # ANALYZABLE FILES
    # =========================================================

    def get_analyzable_files(self) -> list[str]:
        """
        Return source/configuration files suitable
        for project analysis.
        """

        files = []

        for relative_path in self.list_files():
            suffix = Path(
                relative_path
            ).suffix.lower()

            if suffix in self.ANALYZABLE_EXTENSIONS:
                files.append(relative_path)

        return files

    # =========================================================
    # PROJECT CONTEXT
    # =========================================================

    def collect_project_context(
        self,
        max_files: int = 30,
        max_chars_per_file: int = 12000,
    ) -> str:
        """
        Collect relevant project files for AI analysis.

        The collection is intentionally limited so that large
        projects do not create enormous AI prompts.
        """

        analyzable_files = (
            self.get_analyzable_files()
        )

        context_parts = []

        for relative_path in analyzable_files[:max_files]:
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

        return "\n".join(context_parts)


project_tool = ProjectTool(
    Path(__file__).resolve().parents[4]
)