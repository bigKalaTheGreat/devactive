from enum import Enum


class Intent(str, Enum):
    CODING = "coding"
    GENERAL = "general"
    LIVE_INFORMATION = "live_information"
    KNOWLEDGE = "knowledge"
    TOOL_REQUIRED = "tool_required"

    PROJECT_SEARCH = "project_search"
    PROJECT_READ = "project_read"
    PROJECT_ANALYSIS = "project_analysis"
    PROJECT_FIX = "project_fix"
    DEPENDENCY_AUDIT = "dependency_audit"


class AgentRouter:
    """
    Routes user requests to the appropriate DevActive capability.

    The router is project-agnostic and language-agnostic.

    It determines what the user wants DevActive to do rather than
    assuming a particular programming language or framework.
    """

    LIVE_KEYWORDS = {
        "today",
        "now",
        "current",
        "latest",
        "live",
        "recent",
        "this week",
        "this month",
        "price",
        "weather",
        "score",
        "scores",
        "fixture",
        "fixtures",
        "news",
    }

    TOOL_KEYWORDS = {
        "run this",
        "execute this",
        "execute code",
        "run code",
        "calculate",
        "test this",
        "check my file",
    }

    # =========================================================
    # PROJECT FIX
    # =========================================================

    PROJECT_FIX_ACTIONS = {
        "fix",
        "repair",
        "resolve",
        "correct",
        "restore",
    }

    PROJECT_FIX_TARGETS = {
        "project",
        "code",
        "codebase",
        "application",
        "app",
        "software",
        "program",
        "system",
        "repository",
        "repo",
        "frontend",
        "backend",
        "server",
        "client",
        "api",
        "website",
        "webapp",
        "module",
        "component",
        "function",
        "class",
        "package",
        "library",
        "service",
        "route",
        "endpoint",
        "database",
        "db",
        "migration",
        "schema",
        "query",
        "authentication",
        "authorization",
        "login",
        "config",
        "configuration",
        "feature",
        "implementation",
        "dependency",
        "dependencies",
        "build",
        "deployment",
    }

    PROJECT_FIX_PHRASES = {
        "debug and fix",
        "debug then fix",
        "find and fix",
        "find the bug and fix",
        "find bugs and fix",
        "find the issue and fix",
        "find issues and fix",
        "make it work",
        "make this work",
        "make the project work",
        "make my project work",
        "get it working",
        "get the project working",
    }

    # =========================================================
    # PROJECT ANALYSIS
    # =========================================================

    PROJECT_ANALYSIS_KEYWORDS = {
        "find the bug",
        "find bugs",
        "find a bug",
        "find this bug",
        "debug my project",
        "debug the project",
        "debug this project",
        "debug my code",
        "debug the code",
        "debug this code",
        "analyze my project",
        "analyse my project",
        "analyze the project",
        "analyse the project",
        "analyze this project",
        "analyse this project",
        "analyze my code",
        "analyse my code",
        "analyze the code",
        "analyse the code",
        "analyze this code",
        "analyse this code",
        "review my project",
        "review the project",
        "review my code",
        "review the code",
        "review this code",
        "find the problem",
        "find the issue",
        "find issues",
        "why is this failing",
        "why does this fail",
        "why is my project failing",
        "why is the project failing",
        "what is wrong with my code",
        "what is wrong with the code",
        "what is wrong with my project",
        "what is wrong with the project",
    }

    PROJECT_ANALYSIS_ACTIONS = {
        "check",
        "inspect",
        "analyze",
        "analyse",
        "review",
        "debug",
        "audit",
        "examine",
    }

    PROJECT_REFERENCES = {
        "project",
        "codebase",
        "repository",
        "repo",
        "code",
        "application",
        "app",
        "software",
        "system",
        "frontend",
        "backend",
        "front end",
        "back end",
    }

    PROJECT_ANALYSIS_PHRASES = {
        "check the project",
        "check my project",
        "check this project",
        "check the code",
        "check my code",
        "check this code",
        "check the codebase",
        "check my codebase",
        "check this codebase",
        "check the repository",
        "check my repository",
        "check this repository",
        "check the repo",
        "check my repo",
        "check this repo",
        "check the frontend",
        "check my frontend",
        "check this frontend",
        "check the backend",
        "check my backend",
        "check this backend",
        "check the frontend and backend",
        "check my frontend and backend",
        "check the front end and back end",
        "check the project root",
        "inspect the project",
        "inspect my project",
        "inspect this project",
        "inspect the codebase",
        "inspect my codebase",
        "analyze the project",
        "analyse the project",
        "analyze my project",
        "analyse my project",
        "review the project",
        "review my project",
        "review this project",
        "audit the project",
        "audit my project",
        "audit this project",
    }

    # =========================================================
    # PROJECT SEARCH
    # =========================================================

    PROJECT_SEARCH_KEYWORDS = {
        "search project",
        "search the project",
        "search this project",
        "search codebase",
        "search the codebase",
        "search this codebase",
        "find in project",
        "find in the project",
        "find in this project",
        "find in codebase",
        "find in the codebase",
        "find in this codebase",
        "locate in project",
        "locate in the project",
        "look for in project",
        "look for in the project",
        "search for in project",
        "search for in the project",
        "search my project",
        "search my codebase",
    }

    PROJECT_LIST_ACTIONS = {
        "list",
        "show",
        "display",
        "enumerate",
    }

    PROJECT_LIST_REFERENCES = {
        "files",
        "file",
        "directories",
        "directory",
        "folders",
        "folder",
    }

    # =========================================================
    # PROJECT READ
    # =========================================================

    PROJECT_READ_KEYWORDS = {
        "read file",
        "read the file",
        "read this file",
        "open file",
        "open the file",
        "open this file",
        "show file",
        "show the file",
        "show this file",
        "inspect file",
        "inspect the file",
        "inspect this file",
        "view file",
        "view the file",
        "view this file",
        "read project file",
        "open project file",
        "show project file",
    }

    # =========================================================
    # DEPENDENCY AUDIT
    # =========================================================

    DEPENDENCY_KEYWORDS = {
        "dependency",
        "dependencies",
        "package",
        "packages",
        "requirements",
        "requirement",
        "libraries",
        "library",
        "modules",
    }

    DEPENDENCY_AUDIT_ACTIONS = {
        "check",
        "audit",
        "find",
        "detect",
        "identify",
        "compare",
        "verify",
    }

    DEPENDENCY_AUDIT_PHRASES = {
        "missing dependencies",
        "missing dependency",
        "missing packages",
        "missing package",
        "missing requirements",
        "dependencies missing",
        "dependency missing",
        "packages missing",
        "package missing",
        "dependencies not included",
        "dependency not included",
        "packages not included",
        "requirements not included",
        "not in requirements.txt",
        "not included in requirements.txt",
        "missing from requirements.txt",
        "missing from package.json",
    }

    # =========================================================
    # CODING
    # =========================================================

    CODING_KEYWORDS = {
        "python",
        "javascript",
        "typescript",
        "golang",
        "go code",
        "rust",
        "java",
        "kotlin",
        "swift",
        "c++",
        "cpp",
        "c#",
        "csharp",
        "php",
        "ruby",
        "perl",
        "dart",
        "scala",
        "sql",
        "html",
        "css",
        "shell",
        "bash",
        "powershell",
        "fastapi",
        "django",
        "flask",
        "react",
        "nextjs",
        "next.js",
        "vue",
        "angular",
        "svelte",
        "sqlalchemy",
        "postgresql",
        "mysql",
        "mongodb",
        "function",
        "class",
        "api",
        "database",
        "programming",
        "algorithm",
        "git",
        "docker",
        "code",
        "coding",
        "program",
        "software",
        "application",
    }

    # =========================================================
    # CLASSIFICATION
    # =========================================================

    def classify(
        self,
        message: str,
    ) -> Intent:
        text = message.lower().strip()

        if not text:
            return Intent.GENERAL

        # Most specific operations first.

        if self._contains(
            text,
            self.TOOL_KEYWORDS,
        ):
            return Intent.TOOL_REQUIRED

        if self._is_dependency_audit_request(
            text
        ):
            return Intent.DEPENDENCY_AUDIT

        if self._is_project_fix_request(
            text
        ):
            return Intent.PROJECT_FIX

        if self._is_project_analysis_request(
            text
        ):
            return Intent.PROJECT_ANALYSIS

        if self._is_project_list_request(
            text
        ):
            return Intent.PROJECT_SEARCH

        if self._contains(
            text,
            self.PROJECT_READ_KEYWORDS,
        ):
            return Intent.PROJECT_READ

        if self._contains(
            text,
            self.PROJECT_SEARCH_KEYWORDS,
        ):
            return Intent.PROJECT_SEARCH

        if self._contains(
            text,
            self.LIVE_KEYWORDS,
        ):
            return Intent.LIVE_INFORMATION

        if self._contains(
            text,
            self.CODING_KEYWORDS,
        ):
            return Intent.CODING

        return Intent.GENERAL

    # =========================================================
    # PROJECT FIX DETECTION
    # =========================================================

    def _is_project_fix_request(
        self,
        text: str,
    ) -> bool:
        if self._contains(
            text,
            self.PROJECT_FIX_PHRASES,
        ):
            return True

        has_action = self._contains(
            text,
            self.PROJECT_FIX_ACTIONS,
        )

        has_target = self._contains(
            text,
            self.PROJECT_FIX_TARGETS,
        )

        return has_action and has_target

    # =========================================================
    # PROJECT ANALYSIS DETECTION
    # =========================================================

    def _is_project_analysis_request(
        self,
        text: str,
    ) -> bool:
        if self._contains(
            text,
            self.PROJECT_ANALYSIS_KEYWORDS,
        ):
            return True

        if self._contains(
            text,
            self.PROJECT_ANALYSIS_PHRASES,
        ):
            return True

        has_action = self._contains(
            text,
            self.PROJECT_ANALYSIS_ACTIONS,
        )

        has_project_reference = self._contains(
            text,
            self.PROJECT_REFERENCES,
        )

        return (
            has_action
            and has_project_reference
        )

    # =========================================================
    # PROJECT LIST DETECTION
    # =========================================================

    def _is_project_list_request(
        self,
        text: str,
    ) -> bool:
        has_list_action = self._contains(
            text,
            self.PROJECT_LIST_ACTIONS,
        )

        has_file_reference = self._contains(
            text,
            self.PROJECT_LIST_REFERENCES,
        )

        has_project_reference = self._contains(
            text,
            self.PROJECT_REFERENCES,
        )

        return (
            has_list_action
            and has_file_reference
            and has_project_reference
        )

    # =========================================================
    # DEPENDENCY AUDIT DETECTION
    # =========================================================

    def _is_dependency_audit_request(
        self,
        text: str,
    ) -> bool:
        if self._contains(
            text,
            self.DEPENDENCY_AUDIT_PHRASES,
        ):
            return True

        has_dependency = self._contains(
            text,
            self.DEPENDENCY_KEYWORDS,
        )

        has_audit_action = self._contains(
            text,
            self.DEPENDENCY_AUDIT_ACTIONS,
        )

        has_project_reference = self._contains(
            text,
            self.PROJECT_REFERENCES,
        )

        return (
            has_dependency
            and has_audit_action
            and (
                has_project_reference
                or "requirements.txt" in text
                or "package.json" in text
                or "pyproject.toml" in text
            )
        )

    # =========================================================
    # KEYWORD HELPER
    # =========================================================

    @staticmethod
    def _contains(
        text: str,
        keywords: set[str],
    ) -> bool:
        return any(
            keyword in text
            for keyword in keywords
        )


agent_router = AgentRouter()