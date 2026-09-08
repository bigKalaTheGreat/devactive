from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass
class ParsedIntent:
    """
    Structured representation of what the user wants DevActive
    to do.

    The router answers which capability is required.
    ParsedIntent also captures the target and query.
    """

    intent: str
    target: str | None = None
    query: str | None = None
    confidence: float = 0.0


class SemanticIntentParser:
    """
    Converts natural-language requests into structured intents.

    This version uses deterministic semantic rules.
    An LLM fallback can be added later for genuinely ambiguous requests.
    """

    FILE_EXTENSIONS = (
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".go",
        ".rs",
        ".java",
        ".kt",
        ".swift",
        ".php",
        ".rb",
        ".cs",
        ".cpp",
        ".c",
        ".h",
        ".hpp",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".xml",
        ".md",
        ".txt",
    )

    FILE_WORDS = {
        "file",
        "files",
    }

    DIRECTORY_WORDS = {
        "directory",
        "directories",
        "folder",
        "folders",
    }

    SEARCH_ACTIONS = {
        "find",
        "locate",
        "search",
        "show",
        "display",
        "list",
        "give",
        "count",
        "where",
        "how many",
    }

    ANALYSIS_ACTIONS = {
        "analyze",
        "analyse",
        "inspect",
        "review",
        "audit",
        "examine",
        "debug",
    }

    ANALYSIS_PHRASES = {
        "check the project",
        "check this project",
        "check my project",
        "check the code",
        "check this code",
        "check my code",
        "check the codebase",
        "check this codebase",
        "check my codebase",
        "architectural problems",
        "project architecture",
        "full analysis",
        "full project analysis",
    }

    PROJECT_WORDS = {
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
    }

    QUERY_WORDS = (
        "tests",
        "test",
        "source",
        "src",
        "config",
        "configuration",
        "routes",
        "controllers",
        "models",
        "services",
        "components",
        "dependencies",
        "migration",
        "migrations",
    )

    @classmethod
    def parse(cls, text: str) -> ParsedIntent:
        original = text.strip()
        text = original.lower()

        if not text:
            return ParsedIntent(
                intent="general",
                confidence=1.0,
            )

        has_file_reference = cls._has_file_reference(text)
        has_file_word = cls._has_file_word(text)
        has_directory_word = cls._has_directory_word(text)
        has_search_action = cls._has_search_action(text)
        has_analysis_action = cls._has_analysis_action(text)
        has_project_reference = cls._has_project_reference(text)
        has_analysis_phrase = cls._has_analysis_phrase(text)

        # ---------------------------------------------------------
        # Explicit filesystem request
        # ---------------------------------------------------------
        if (
            has_search_action
            and (
                has_file_reference
                or has_file_word
                or has_directory_word
            )
        ):
            target = (
                "directories"
                if has_directory_word
                else "files"
            )

            query = cls._extract_query(
                original,
                target=target,
            )

            return ParsedIntent(
                intent="project_search",
                target=target,
                query=query,
                confidence=0.95,
            )

        # ---------------------------------------------------------
        # Analysis request
        # ---------------------------------------------------------
        if (
            has_analysis_action
            and (
                has_project_reference
                or has_analysis_phrase
            )
        ):
            return ParsedIntent(
                intent="project_analysis",
                target="project",
                query=original,
                confidence=0.95,
            )

        # ---------------------------------------------------------
        # Explicit analysis phrase
        # ---------------------------------------------------------
        if has_analysis_phrase:
            return ParsedIntent(
                intent="project_analysis",
                target="project",
                query=original,
                confidence=0.90,
            )

        return ParsedIntent(
            intent="general",
            confidence=0.50,
        )

    @classmethod
    def _has_file_reference(cls, text: str) -> bool:
        """
        Detect an actual filename such as executor.py rather than
        merely detecting the extension.
        """

        pattern = (
            r"\b[\w.-]+"
            r"(?:"
            + "|".join(re.escape(ext) for ext in cls.FILE_EXTENSIONS)
            + r")\b"
        )

        return bool(re.search(pattern, text))

    @classmethod
    def _has_file_word(cls, text: str) -> bool:
        return any(
            re.search(rf"\b{re.escape(word)}\b", text)
            for word in cls.FILE_WORDS
        )

    @classmethod
    def _has_directory_word(cls, text: str) -> bool:
        return any(
            re.search(rf"\b{re.escape(word)}\b", text)
            for word in cls.DIRECTORY_WORDS
        )

    @classmethod
    def _has_search_action(cls, text: str) -> bool:
        return any(
            (
                re.search(
                    rf"\b{re.escape(action)}\b",
                    text,
                )
                if " " not in action
                else action in text
            )
            for action in cls.SEARCH_ACTIONS
        )

    @classmethod
    def _has_analysis_action(cls, text: str) -> bool:
        return any(
            re.search(
                rf"\b{re.escape(action)}\b",
                text,
            )
            for action in cls.ANALYSIS_ACTIONS
        )

    @classmethod
    def _has_project_reference(cls, text: str) -> bool:
        return any(
            re.search(
                rf"\b{re.escape(reference)}\b",
                text,
            )
            for reference in cls.PROJECT_WORDS
        )

    @classmethod
    def _has_analysis_phrase(cls, text: str) -> bool:
        return any(
            phrase in text
            for phrase in cls.ANALYSIS_PHRASES
        )

    @classmethod
    def _extract_query(
        cls,
        text: str,
        target: str,
    ) -> str | None:
        """
        Extract the meaningful filesystem target.

        Examples:

        find executor.py
            -> executor.py

        show me the test files
            -> test

        search this project for tests directory
            -> tests
        """

        # ---------------------------------------------------------
        # First priority: actual filename
        # ---------------------------------------------------------
        filename_pattern = (
            r"\b[\w.-]+"
            r"(?:"
            + "|".join(
                re.escape(ext)
                for ext in cls.FILE_EXTENSIONS
            )
            + r")\b"
        )

        filename_match = re.search(
            filename_pattern,
            text,
            flags=re.IGNORECASE,
        )

        if filename_match:
            return filename_match.group(0)

        # ---------------------------------------------------------
        # Directory names
        # ---------------------------------------------------------
        directory_candidates = (
            "tests",
            "test",
            "src",
            "source",
            "config",
            "configuration",
            "migrations",
            "migration",
            "routes",
            "controllers",
            "models",
            "services",
            "components",
        )

        for word in directory_candidates:
            if re.search(
                rf"\b{re.escape(word)}\b",
                text,
                flags=re.IGNORECASE,
            ):
                return word

        # ---------------------------------------------------------
        # General search targets
        # ---------------------------------------------------------
        for word in cls.QUERY_WORDS:
            if re.search(
                rf"\b{re.escape(word)}\b",
                text,
                flags=re.IGNORECASE,
            ):
                return word

        return None