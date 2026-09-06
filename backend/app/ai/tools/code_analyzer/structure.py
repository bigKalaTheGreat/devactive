from __future__ import annotations

import re
from pathlib import Path


class CodeStructureParser:
    """
    Lightweight, language-agnostic source structure parser.

    Extracts:
        - imports
        - functions
        - classes

    This parser does not execute source code.
    """

    IMPORT_PATTERNS = {
        "Python": (
            re.compile(r"^\s*import\s+([A-Za-z0-9_.$]+)"),
            re.compile(r"^\s*from\s+([A-Za-z0-9_.$]+)\s+import\s+"),
        ),
        "JavaScript": (
            re.compile(
                r"^\s*import\s+(?:.+?\s+from\s+)?['\"]([^'\"]+)['\"]"
            ),
            re.compile(
                r"^\s*(?:const|let|var)\s+.+?=\s*require\(['\"]([^'\"]+)['\"]\)"
            ),
        ),
        "TypeScript": (
            re.compile(
                r"^\s*import\s+(?:.+?\s+from\s+)?['\"]([^'\"]+)['\"]"
            ),
            re.compile(
                r"^\s*(?:const|let|var)\s+.+?=\s*require\(['\"]([^'\"]+)['\"]\)"
            ),
        ),
        "Go": (
            re.compile(r'^\s*import\s+"([^"]+)"'),
        ),
        "Rust": (
            re.compile(r"^\s*use\s+([^;]+);"),
        ),
        "Java": (
            re.compile(r"^\s*import\s+([^;]+);"),
        ),
        "Kotlin": (
            re.compile(r"^\s*import\s+(.+)$"),
        ),
        "C#": (
            re.compile(r"^\s*using\s+([^;]+);"),
        ),
        "F#": (
            re.compile(r"^\s*open\s+(.+)$"),
        ),
        "PHP": (
            re.compile(r"^\s*use\s+([^;]+);"),
            re.compile(r"^\s*require(?:_once)?\s*\(?['\"]([^'\"]+)['\"]"),
        ),
        "Ruby": (
            re.compile(
                r"^\s*require(?:_relative)?\s+['\"]([^'\"]+)['\"]"
            ),
        ),
        "Elixir": (
            re.compile(
                r"^\s*(?:alias|import|require|use)\s+([A-Za-z0-9_.]+)"
            ),
        ),
        "Dart": (
            re.compile(r"^\s*import\s+['\"]([^'\"]+)['\"]"),
        ),
        "Swift": (
            re.compile(r"^\s*import\s+([A-Za-z0-9_]+)"),
        ),
        "C": (
            re.compile(
                r'^\s*#include\s*[<"]([^>"]+)[>"]'
            ),
        ),
        "C++": (
            re.compile(
                r'^\s*#include\s*[<"]([^>"]+)[>"]'
            ),
        ),
    }

    FUNCTION_PATTERNS = {
        "Python": re.compile(
            r"^\s*(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "JavaScript": re.compile(
            r"^\s*(?:async\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "TypeScript": re.compile(
            r"^\s*(?:async\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "Go": re.compile(
            r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "Rust": re.compile(
            r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "Java": re.compile(
            r"^\s*(?:public|private|protected|static|final|\s)+"
            r"[A-Za-z_<>\[\]]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\("
        ),
        "Kotlin": re.compile(
            r"^\s*(?:public|private|protected|internal|suspend|\s)*"
            r"fun\s+([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "C#": re.compile(
            r"^\s*(?:public|private|protected|internal|static|async|\s)+"
            r"[\w<>\[\],.?]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\("
        ),
        "F#": re.compile(
            r"^\s*let\s+(?:rec\s+)?([A-Za-z_][A-Za-z0-9_']*)"
        ),
        "Ruby": re.compile(
            r"^\s*def\s+([A-Za-z_][A-Za-z0-9_!?=]*)"
        ),
        "Elixir": re.compile(
            r"^\s*defp?\s+([A-Za-z_][A-Za-z0-9_!?]*)"
        ),
        "Dart": re.compile(
            r"^\s*(?:Future<.*?>\s+|void\s+|[A-Za-z_][\w<>]*\s+)?"
            r"([A-Za-z_][A-Za-z0-9_]*)\s*\("
        ),
        "Swift": re.compile(
            r"^\s*(?:public\s+|private\s+|internal\s+|"
            r"static\s+|mutating\s+|override\s+)*"
            r"func\s+([A-Za-z_][A-Za-z0-9_]*)"
        ),
    }

    CLASS_PATTERNS = {
        "Python": re.compile(
            r"^\s*class\s+([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "JavaScript": re.compile(
            r"^\s*class\s+([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "TypeScript": re.compile(
            r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "Go": re.compile(
            r"^\s*type\s+([A-Za-z_][A-Za-z0-9_]*)\s+struct"
        ),
        "Rust": re.compile(
            r"^\s*(?:pub\s+)?(?:struct|enum|trait)\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "Java": re.compile(
            r"^\s*(?:public\s+|private\s+|protected\s+|"
            r"abstract\s+|final\s+)*class\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "Kotlin": re.compile(
            r"^\s*(?:data\s+|sealed\s+|open\s+|abstract\s+)?class\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "C#": re.compile(
            r"^\s*(?:public\s+|private\s+|internal\s+|"
            r"abstract\s+|sealed\s+|partial\s+)*class\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "F#": re.compile(
            r"^\s*type\s+([A-Za-z_][A-Za-z0-9_']*)"
        ),
        "Ruby": re.compile(
            r"^\s*class\s+([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "Dart": re.compile(
            r"^\s*(?:abstract\s+)?class\s+"
            r"([A-Za-z_][A-Za-z0-9_]*)"
        ),
        "Swift": re.compile(
            r"^\s*(?:public\s+|final\s+|open\s+|internal\s+)*"
            r"class\s+([A-Za-z_][A-Za-z0-9_]*)"
        ),
    }

    def parse(
        self,
        path: Path,
        language: str | None,
    ) -> dict[str, list[str]]:
        if not language:
            return {
                "imports": [],
                "functions": [],
                "classes": [],
            }

        try:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return {
                "imports": [],
                "functions": [],
                "classes": [],
            }

        imports = self._extract(
            text,
            self.IMPORT_PATTERNS.get(language, ()),
        )

        functions = self._extract(
            text,
            self._patterns_for(
                self.FUNCTION_PATTERNS,
                language,
            ),
        )

        classes = self._extract(
            text,
            self._patterns_for(
                self.CLASS_PATTERNS,
                language,
            ),
        )

        return {
            "imports": self._unique(imports),
            "functions": self._unique(functions),
            "classes": self._unique(classes),
        }

    @staticmethod
    def _patterns_for(
        patterns: dict[str, re.Pattern],
        language: str,
    ) -> tuple[re.Pattern, ...]:
        pattern = patterns.get(language)

        if pattern is None:
            return ()

        return (pattern,)

    @staticmethod
    def _extract(
        text: str,
        patterns: tuple[re.Pattern, ...],
    ) -> list[str]:
        results: list[str] = []

        for line in text.splitlines():
            for pattern in patterns:
                match = pattern.search(line)

                if not match:
                    continue

                if match.groups():
                    results.append(
                        match.group(1).strip()
                    )

        return results

    @staticmethod
    def _unique(values: list[str]) -> list[str]:
        return list(
            dict.fromkeys(
                value
                for value in values
                if value
            )
        )