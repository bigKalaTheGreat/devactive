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


class AgentRouter:
    """
    Routes user requests to the appropriate DevActive capability.

    The router is project-agnostic and language-agnostic.

    It determines what the user wants to do rather than assuming
    a particular programming language or framework.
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
        # Project-level targets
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

        # Application layers
        "frontend",
        "backend",
        "server",
        "client",
        "api",
        "website",
        "webapp",

        # Code structures
        "module",
        "component",
        "function",
        "class",
        "package",
        "library",
        "service",
        "route",
        "endpoint",

        # Infrastructure / data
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

        # Features / implementation
        "feature",
        "implementation",
        "integration",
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
        "review this project",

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
    # GENERAL CODING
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

    def classify(self, message: str) -> Intent:
        """
        Classify the user's request.

        Project-fixing requests have higher priority than ordinary
        coding requests so that messages such as:

            "fix my Go backend"

        become PROJECT_FIX instead of CODING.
        """

        text = message.lower().strip()

        if not text:
            return Intent.GENERAL

        # -----------------------------------------------------
        # 1. Explicit local tool execution
        # -----------------------------------------------------

        if self._contains(
            text,
            self.TOOL_KEYWORDS,
        ):
            return Intent.TOOL_REQUIRED

        # -----------------------------------------------------
        # 2. Project modification
        # -----------------------------------------------------

        if self._is_project_fix_request(text):
            return Intent.PROJECT_FIX

        # -----------------------------------------------------
        # 3. Project analysis
        # -----------------------------------------------------

        if self._contains(
            text,
            self.PROJECT_ANALYSIS_KEYWORDS,
        ):
            return Intent.PROJECT_ANALYSIS

        # -----------------------------------------------------
        # 4. Project file reading
        # -----------------------------------------------------

        if self._contains(
            text,
            self.PROJECT_READ_KEYWORDS,
        ):
            return Intent.PROJECT_READ

        # -----------------------------------------------------
        # 5. Project searching
        # -----------------------------------------------------

        if self._contains(
            text,
            self.PROJECT_SEARCH_KEYWORDS,
        ):
            return Intent.PROJECT_SEARCH

        # -----------------------------------------------------
        # 6. Live information
        # -----------------------------------------------------

        if self._contains(
            text,
            self.LIVE_KEYWORDS,
        ):
            return Intent.LIVE_INFORMATION

        # -----------------------------------------------------
        # 7. General coding
        # -----------------------------------------------------

        if self._contains(
            text,
            self.CODING_KEYWORDS,
        ):
            return Intent.CODING

        # -----------------------------------------------------
        # 8. General conversation
        # -----------------------------------------------------

        return Intent.GENERAL

    # =========================================================
    # PROJECT FIX DETECTION
    # =========================================================

    def _is_project_fix_request(
        self,
        text: str,
    ) -> bool:
        """
        Detect requests to modify/fix a project.

        This is deliberately language-agnostic.

        Examples that should match:

            fix my project
            fix the frontend
            fix the backend
            fix my Go backend
            fix my Rust application
            fix my Java project
            repair the API
            correct the frontend
            resolve the backend issue
            debug and fix my project
            find and fix the bug
        """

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
    # KEYWORD MATCHING
    # =========================================================

    @staticmethod
    def _contains(
        text: str,
        keywords: set[str],
    ) -> bool:
        """
        Return True if any keyword or phrase appears
        in the user's message.
        """

        return any(
            keyword in text
            for keyword in keywords
        )


agent_router = AgentRouter()