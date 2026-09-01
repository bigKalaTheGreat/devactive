from dataclasses import dataclass
from typing import Any

from app.tools.executor import ToolExecutionResult


@dataclass
class ToolReasoningContext:
    """
    Structured interpretation of tool execution results.

    This layer sits between tool execution and the AI provider.
    It does not generate the final answer. It prepares reliable
    evidence for the reasoning model.
    """

    tool_name: str
    success: bool
    has_data: bool
    evidence: list[dict[str, Any]]
    error: str | None = None


class ToolResultReasoner:
    """
    Converts raw tool execution results into structured
    reasoning context.
    """

    def analyze(
        self,
        result: ToolExecutionResult,
    ) -> ToolReasoningContext:

        if not result.success:
            return ToolReasoningContext(
                tool_name=result.tool_name,
                success=False,
                has_data=False,
                evidence=[],
                error=result.error,
            )

        if not result.data:
            return ToolReasoningContext(
                tool_name=result.tool_name,
                success=True,
                has_data=False,
                evidence=[],
            )

        evidence = self._normalize_evidence(
            result.data
        )

        return ToolReasoningContext(
            tool_name=result.tool_name,
            success=True,
            has_data=bool(evidence),
            evidence=evidence,
        )

    def _normalize_evidence(
        self,
        data: Any,
    ) -> list[dict[str, Any]]:
        """
        Normalize tool output into evidence records.

        Search tools normally return a list of dictionaries.
        Other tools may return different structures.
        """

        if isinstance(data, list):

            normalized = []

            for item in data:

                if isinstance(item, dict):

                    normalized.append(
                        {
                            "title": str(
                                item.get(
                                    "title",
                                    "",
                                )
                            ),
                            "url": str(
                                item.get(
                                    "url",
                                    "",
                                )
                            ),
                            "snippet": str(
                                item.get(
                                    "snippet",
                                    "",
                                )
                            ),
                            "source": str(
                                item.get(
                                    "source",
                                    "",
                                )
                            ),
                        }
                    )

                else:
                    normalized.append(
                        {
                            "content": str(item),
                        }
                    )

            return normalized

        return [
            {
                "content": str(data),
            }
        ]

    def build_prompt_context(
        self,
        contexts: list[ToolReasoningContext],
    ) -> str:
        """
        Convert structured tool reasoning contexts into
        a controlled evidence section for the AI provider.
        """

        if not contexts:
            return "No external tool evidence is available."

        sections = []

        for context in contexts:

            if not context.success:
                sections.append(
                    f"""
TOOL: {context.tool_name}

STATUS: FAILED

ERROR:
{context.error}

The failed tool must not be treated as evidence.
"""
                )
                continue

            if not context.has_data:
                sections.append(
                    f"""
TOOL: {context.tool_name}

STATUS: SUCCESS

RESULT: No usable evidence was returned.
"""
                )
                continue

            evidence_lines = []

            for index, evidence in enumerate(
                context.evidence,
                start=1,
            ):

                title = evidence.get(
                    "title",
                    "",
                )

                url = evidence.get(
                    "url",
                    "",
                )

                snippet = evidence.get(
                    "snippet",
                    "",
                )

                source = evidence.get(
                    "source",
                    "",
                )

                content = evidence.get(
                    "content",
                    "",
                )

                if title:
                    evidence_lines.append(
                        f"RESULT {index} TITLE: {title}"
                    )

                if url:
                    evidence_lines.append(
                        f"RESULT {index} URL: {url}"
                    )

                if source:
                    evidence_lines.append(
                        f"RESULT {index} SOURCE: {source}"
                    )

                if snippet:
                    evidence_lines.append(
                        f"RESULT {index} SNIPPET: {snippet}"
                    )

                if content:
                    evidence_lines.append(
                        f"RESULT {index} CONTENT: {content}"
                    )

                evidence_lines.append("")

            sections.append(
                f"""
TOOL: {context.tool_name}

STATUS: SUCCESS

EVIDENCE:

{chr(10).join(evidence_lines)}
"""
            )

        return "\n\n".join(sections)


tool_result_reasoner = ToolResultReasoner()