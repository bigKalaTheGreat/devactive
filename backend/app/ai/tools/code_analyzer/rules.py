from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CodeRule:
    """
    Defines a rule used by the code analyzer.

    Rules describe what the analyzer should look for.
    They do not perform the analysis themselves.
    """

    name: str
    description: str


RULES = (
    CodeRule(
        name="todo",
        description="Find TODO markers that indicate unfinished work.",
    ),
    CodeRule(
        name="fixme",
        description="Find FIXME markers that indicate known problems.",
    ),
    CodeRule(
        name="hack",
        description="Find HACK markers that indicate temporary workarounds.",
    ),
    CodeRule(
        name="xxx",
        description="Find XXX markers that indicate suspicious or incomplete code.",
    ),
    CodeRule(
        name="large_file",
        description="Identify unusually large source files.",
    ),
)


# Files above this number of lines are considered large.
LARGE_FILE_THRESHOLD = 500


# Markers that commonly indicate unfinished or suspicious code.
CODE_MARKERS = {
    "TODO": "unfinished work",
    "FIXME": "known problem",
    "HACK": "temporary workaround",
    "XXX": "suspicious or incomplete code",
}


def rule_names() -> list[str]:
    """Return the names of all enabled analysis rules."""
    return [
        rule.name
        for rule in RULES
    ]