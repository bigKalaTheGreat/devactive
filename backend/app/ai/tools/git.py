from __future__ import annotations
from app.ai.tools.project import project_tool

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class GitCommandResult:
    success: bool
    command: str
    output: str
    returncode: int | None


class GitTool:
    """
    Git operations for DevActive.

    Responsibilities:
        - Detect Git repository
        - Inspect status
        - Inspect diff
        - Create safe feature branches
        - Stage selected files
        - Commit changes
        - Push feature branches
        - Create GitHub pull requests

    Safety rules:
        - Never push directly to main/master.
        - Never merge pull requests.
        - Never force push.
        - Never stage .venv files.
        - Never stage __pycache__ files.
        - Never stage Alembic files.
        - Only operate inside the detected project root.
    """

    PROTECTED_BRANCHES = {
        "main",
        "master",
        "develop",
        "development",
    }

    EXCLUDED_PARTS = {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".next",
    }

    EXCLUDED_NAMES = {
        "pyvenv.cfg",
    }

    EXCLUDED_DIRECTORIES = {
        "alembic",
    }

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    # =========================================================
    # BASIC GIT INFORMATION
    # =========================================================

    def is_git_repository(self) -> bool:
        """
        Determine whether the project root is a Git repository.
        """

        result = self._run(
            [
                "git",
                "rev-parse",
                "--is-inside-work-tree",
            ]
        )

        return (
            result.success
            and result.output.strip().lower() == "true"
        )

    def current_branch(self) -> str | None:
        """
        Return the current Git branch.
        """

        result = self._run(
            [
                "git",
                "branch",
                "--show-current",
            ]
        )

        if not result.success:
            return None

        branch = result.output.strip()

        return branch or None

    def repository_name(self) -> str | None:
        """
        Return the GitHub repository name when available.

        Example:

            ayandipe/devactive
        """

        result = self._run(
            [
                "git",
                "remote",
                "get-url",
                "origin",
            ]
        )

        if not result.success:
            return None

        remote = result.output.strip()

        if not remote:
            return None

        # HTTPS:
        #
        # https://github.com/owner/repository.git
        #
        # SSH:
        #
        # git@github.com:owner/repository.git

        match = re.search(
            r"github\.com[/:]([^/]+)/([^/\s]+?)(?:\.git)?$",
            remote,
            re.IGNORECASE,
        )

        if not match:
            return None

        owner = match.group(1)
        repository = match.group(2)

        return f"{owner}/{repository}"

    # =========================================================
    # STATUS
    # =========================================================

    def status(self) -> str:
        """
        Return Git status.
        """

        result = self._run(
            [
                "git",
                "status",
                "--short",
            ]
        )

        if not result.success:
            return result.output

        return result.output.strip()

    def diff(self) -> str:
        """
        Return the working-tree diff.
        """

        result = self._run(
            [
                "git",
                "diff",
                "--",
            ]
        )

        if not result.success:
            return ""

        return result.output

    def staged_diff(self) -> str:
        """
        Return the staged diff.
        """

        result = self._run(
            [
                "git",
                "diff",
                "--cached",
                "--",
            ]
        )

        if not result.success:
            return ""

        return result.output

    # =========================================================
    # PATH SAFETY
    # =========================================================

    def validate_path(
        self,
        path: str,
    ) -> bool:
        """
        Verify that a path is safe for DevActive Git operations.
        """

        if not isinstance(path, str):
            return False

        path = path.strip()

        if not path:
            return False

        normalized = path.replace("\\", "/")

        # Reject absolute Windows paths.
        if re.match(
            r"^[A-Za-z]:/",
            normalized,
        ):
            return False

        # Reject Unix absolute paths.
        if normalized.startswith("/"):
            return False

        path_obj = Path(normalized)

        # Reject traversal.
        if ".." in path_obj.parts:
            return False

        parts_lower = {
            part.lower()
            for part in path_obj.parts
        }

        if parts_lower.intersection(
            {
                part.lower()
                for part in self.EXCLUDED_PARTS
            }
        ):
            return False

        if path_obj.name.lower() in {
            name.lower()
            for name in self.EXCLUDED_NAMES
        }:
            return False

        if any(
            part.lower()
            in {
                directory.lower()
                for directory in self.EXCLUDED_DIRECTORIES
            }
            for part in path_obj.parts
        ):
            return False

        try:
            resolved = (
                self.root / normalized
            ).resolve()
        except Exception:
            return False

        try:
            resolved.relative_to(
                self.root
            )
        except ValueError:
            return False

        return True

    # =========================================================
    # FILTER CHANGES
    # =========================================================

    def filter_safe_paths(
        self,
        paths: list[str],
    ) -> tuple[list[str], list[str]]:
        """
        Separate safe paths from rejected paths.
        """

        safe = []
        rejected = []

        for path in paths:

            if self.validate_path(path):
                safe.append(
                    path.replace("\\", "/")
                )
            else:
                rejected.append(path)

        return safe, rejected

    # =========================================================
    # BRANCH
    # =========================================================

    def create_branch(
        self,
        branch_name: str,
    ) -> GitCommandResult:
        """
        Create and switch to a new feature branch.

        DevActive refuses protected branches.
        """

        branch_name = self._sanitize_branch_name(
            branch_name
        )

        if not branch_name:
            return GitCommandResult(
                success=False,
                command="git checkout -b",
                output="Invalid branch name.",
                returncode=None,
            )

        if branch_name.lower() in self.PROTECTED_BRANCHES:
            return GitCommandResult(
                success=False,
                command="git checkout -b",
                output=(
                    f"Refusing to create protected branch "
                    f"'{branch_name}'."
                ),
                returncode=None,
            )

        current = self.current_branch()

        if current == branch_name:
            return GitCommandResult(
                success=True,
                command="git checkout -b",
                output=(
                    f"Already on branch '{branch_name}'."
                ),
                returncode=0,
            )

        existing = self._run(
            [
                "git",
                "show-ref",
                "--verify",
                "--quiet",
                f"refs/heads/{branch_name}",
            ]
        )

        if existing.success:
            return GitCommandResult(
                success=False,
                command="git checkout -b",
                output=(
                    f"Branch '{branch_name}' already exists."
                ),
                returncode=1,
            )

        return self._run(
            [
                "git",
                "checkout",
                "-b",
                branch_name,
            ]
        )

    # =========================================================
    # STAGING
    # =========================================================

    def stage_files(
        self,
        paths: list[str],
    ) -> GitCommandResult:
        """
        Stage only validated project files.

        DevActive deliberately avoids:

            git add .

        """

        safe_paths, rejected = (
            self.filter_safe_paths(paths)
        )

        if rejected:
            return GitCommandResult(
                success=False,
                command="git add",
                output=(
                    "Unsafe paths rejected:\n"
                    + "\n".join(
                        f"- {path}"
                        for path in rejected
                    )
                ),
                returncode=None,
            )

        if not safe_paths:
            return GitCommandResult(
                success=False,
                command="git add",
                output="No safe files were provided.",
                returncode=None,
            )

        return self._run(
            [
                "git",
                "add",
                "--",
                *safe_paths,
            ]
        )

    # =========================================================
    # STAGED FILES
    # =========================================================

    def staged_files(self) -> list[str]:
        """
        Return files currently staged for commit.
        """

        result = self._run(
            [
                "git",
                "diff",
                "--cached",
                "--name-only",
            ]
        )

        if not result.success:
            return []

        files = []

        for line in result.output.splitlines():

            path = line.strip()

            if not path:
                continue

            files.append(
                path.replace("\\", "/")
            )

        return files

    def validate_staged_files(self) -> tuple[
        bool,
        list[str],
    ]:
        """
        Verify that every staged file is safe.
        """

        staged = self.staged_files()

        unsafe = [
            path
            for path in staged
            if not self.validate_path(path)
        ]

        return (
            not unsafe,
            unsafe,
        )

    # =========================================================
    # COMMIT
    # =========================================================

    def commit(
        self,
        message: str,
    ) -> GitCommandResult:
        """
        Commit staged changes.

        DevActive does not automatically amend commits.
        """

        branch = self.current_branch()

        if not branch:
            return GitCommandResult(
                success=False,
                command="git commit",
                output="Could not determine current branch.",
                returncode=None,
            )

        if branch.lower() in self.PROTECTED_BRANCHES:
            return GitCommandResult(
                success=False,
                command="git commit",
                output=(
                    f"Refusing to commit automated changes "
                    f"directly on protected branch '{branch}'."
                ),
                returncode=None,
            )

        valid, unsafe = (
            self.validate_staged_files()
        )

        if not valid:
            return GitCommandResult(
                success=False,
                command="git commit",
                output=(
                    "Unsafe staged files detected:\n"
                    + "\n".join(
                        f"- {path}"
                        for path in unsafe
                    )
                ),
                returncode=None,
            )

        if not self.staged_files():
            return GitCommandResult(
                success=False,
                command="git commit",
                output="No files are staged.",
                returncode=None,
            )

        message = self._sanitize_commit_message(
            message
        )

        if not message:
            return GitCommandResult(
                success=False,
                command="git commit",
                output="Commit message cannot be empty.",
                returncode=None,
            )

        return self._run(
            [
                "git",
                "commit",
                "-m",
                message,
            ]
        )

    # =========================================================
    # PUSH
    # =========================================================

    def push(
        self,
        branch: str | None = None,
    ) -> GitCommandResult:
        """
        Push a feature branch to origin.

        Never force pushes.
        Never pushes main/master.
        """

        branch = branch or self.current_branch()

        if not branch:
            return GitCommandResult(
                success=False,
                command="git push",
                output="Could not determine branch.",
                returncode=None,
            )

        if branch.lower() in self.PROTECTED_BRANCHES:
            return GitCommandResult(
                success=False,
                command="git push",
                output=(
                    f"Refusing to push protected branch "
                    f"'{branch}'."
                ),
                returncode=None,
            )

        return self._run(
            [
                "git",
                "push",
                "--set-upstream",
                "origin",
                branch,
            ],
            timeout=180,
        )

    # =========================================================
    # GITHUB PR
    # =========================================================

    def create_pull_request(
        self,
        title: str,
        body: str,
        base: str = "main",
    ) -> GitCommandResult:
        """
        Create a GitHub pull request using GitHub CLI.

        This function ONLY creates the PR.

        It does NOT:
            - merge
            - close the PR
            - close issues directly
        """

        branch = self.current_branch()

        if not branch:
            return GitCommandResult(
                success=False,
                command="gh pr create",
                output="Could not determine current branch.",
                returncode=None,
            )

        if branch.lower() in self.PROTECTED_BRANCHES:
            return GitCommandResult(
                success=False,
                command="gh pr create",
                output=(
                    f"Refusing to create automated PR "
                    f"from protected branch '{branch}'."
                ),
                returncode=None,
            )

        if base.lower() in {
            branch.lower(),
        }:
            return GitCommandResult(
                success=False,
                command="gh pr create",
                output=(
                    "PR base branch cannot be the same "
                    "as the feature branch."
                ),
                returncode=None,
            )

        title = self._sanitize_commit_message(
            title
        )

        if not title:
            return GitCommandResult(
                success=False,
                command="gh pr create",
                output="PR title cannot be empty.",
                returncode=None,
            )

        result = self._run(
            [
                "gh",
                "pr",
                "create",
                "--base",
                base,
                "--head",
                branch,
                "--title",
                title,
                "--body",
                body,
            ],
            timeout=120,
        )

        return result

    # =========================================================
    # PR URL
    # =========================================================

    def extract_pr_url(
        self,
        output: str,
    ) -> str | None:
        """
        Extract a GitHub pull-request URL.
        """

        if not output:
            return None

        match = re.search(
            r"https://github\.com/"
            r"[^/\s]+/"
            r"[^/\s]+/"
            r"pull/"
            r"\d+",
            output,
            re.IGNORECASE,
        )

        if not match:
            return None

        return match.group(0)

    # =========================================================
    # REMOTE
    # =========================================================

    def remote_url(self) -> str | None:
        """
        Return origin remote URL.
        """

        result = self._run(
            [
                "git",
                "remote",
                "get-url",
                "origin",
            ]
        )

        if not result.success:
            return None

        remote = result.output.strip()

        return remote or None

    # =========================================================
    # COMMAND RUNNER
    # =========================================================

    def _run(
        self,
        command: list[str],
        timeout: int = 60,
    ) -> GitCommandResult:
        """
        Execute a Git/GitHub CLI command inside the project.
        """

        command_text = " ".join(
            self._quote_for_display(
                part
            )
            for part in command
        )

        print(
            f"[GitTool] Running: {command_text}"
        )

        try:

            process = subprocess.run(
                command,
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=timeout,
                shell=False,
            )

            output = (
                process.stdout
                + "\n"
                + process.stderr
            ).strip()

            return GitCommandResult(
                success=(
                    process.returncode == 0
                ),
                command=command_text,
                output=output,
                returncode=process.returncode,
            )

        except subprocess.TimeoutExpired:

            return GitCommandResult(
                success=False,
                command=command_text,
                output=(
                    f"Command timed out after "
                    f"{timeout} seconds."
                ),
                returncode=None,
            )

        except FileNotFoundError as exc:

            executable = (
                command[0]
                if command
                else "command"
            )

            return GitCommandResult(
                success=False,
                command=command_text,
                output=(
                    f"Required command '{executable}' "
                    "was not found."
                ),
                returncode=None,
            )

        except Exception as exc:

            return GitCommandResult(
                success=False,
                command=command_text,
                output=str(exc),
                returncode=None,
            )

    # =========================================================
    # NAME SANITIZATION
    # =========================================================

    @staticmethod
    def _sanitize_branch_name(
        branch_name: str,
    ) -> str:
        """
        Convert a generated branch name into a safe
        Git branch name.
        """

        if not branch_name:
            return ""

        branch_name = branch_name.strip().lower()

        branch_name = re.sub(
            r"[^a-z0-9._/-]+",
            "-",
            branch_name,
        )

        branch_name = re.sub(
            r"-+",
            "-",
            branch_name,
        )

        branch_name = branch_name.strip(
            "./-"
        )

        if not branch_name:
            return ""

        if len(branch_name) > 100:
            branch_name = branch_name[:100].rstrip(
                "./-"
            )

        return branch_name

    @staticmethod
    def _sanitize_commit_message(
        message: str,
    ) -> str:
        """
        Normalize a commit/PR title.
        """

        if not isinstance(
            message,
            str,
        ):
            return ""

        message = " ".join(
            message.strip().split()
        )

        if len(message) > 200:
            message = message[:200].rstrip()

        return message

    @staticmethod
    def _quote_for_display(
        value: str,
    ) -> str:
        """
        Quote command arguments only for logging.
        """

        if not value:
            return '""'

        if any(
            character.isspace()
            for character in value
        ):
            return f'"{value}"'

        return value


git_tool = GitTool(
    project_tool.root
)