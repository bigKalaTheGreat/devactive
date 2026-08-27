from dataclasses import dataclass
from enum import Enum


class Decision(str, Enum):
    """
    Capabilities DevActive can currently select.
    """

    KNOWLEDGE = "knowledge"
    WEB_SEARCH = "web_search"
    DIRECT = "direct"


@dataclass
class RoutingDecision:
    """
    Result produced by the orchestration layer.
    """

    decision: Decision
    reason: str
    tool_name: str | None = None


class AIOrchestrator:
    """
    DevActive's capability-selection layer.

    Phase 1 uses deterministic routing as a temporary
    control mechanism.

    The architecture is designed so that a future local
    reasoning model can replace this decision mechanism
    without changing the tools, RAG, memory, or provider layers.
    """

    WEB_INDICATORS = (
        "latest",
        "today",
        "current",
        "currently",
        "recent",
        "recently",
        "news",
        "this week",
        "this month",
        "this year",
        "fixture",
        "fixtures",
        "score",
        "scores",
        "standings",
        "weather",
        "price",
        "prices",
        "stock",
        "exchange rate",
    )

    KNOWLEDGE_INDICATORS = (
        "what is",
        "what are",
        "explain",
        "how does",
        "how do",
        "why does",
        "why do",
        "difference between",
        "define",
        "meaning of",
    )

    def decide(self, message: str) -> RoutingDecision:
        """
        Determine which DevActive capability should be used.

        This does not attempt to understand every possible
        question. It identifies the capability required to
        answer the request.
        """

        text = message.lower().strip()

        if not text:
            return RoutingDecision(
                decision=Decision.DIRECT,
                reason="The request is empty.",
            )

        if self._requires_web(text):
            return RoutingDecision(
                decision=Decision.WEB_SEARCH,
                reason=(
                    "The request requires current or externally "
                    "verified information."
                ),
                tool_name="web_search",
            )

        if self._requires_knowledge(text):
            return RoutingDecision(
                decision=Decision.KNOWLEDGE,
                reason=(
                    "The request may benefit from DevActive's "
                    "trusted knowledge base."
                ),
            )

        return RoutingDecision(
            decision=Decision.DIRECT,
            reason=(
                "No external capability is currently required. "
                "The request can be handled by the reasoning provider."
            ),
        )

    def _requires_web(self, text: str) -> bool:
        return any(
            indicator in text
            for indicator in self.WEB_INDICATORS
        )

    def _requires_knowledge(self, text: str) -> bool:
        return any(
            indicator in text
            for indicator in self.KNOWLEDGE_INDICATORS
        )


orchestrator = AIOrchestrator()