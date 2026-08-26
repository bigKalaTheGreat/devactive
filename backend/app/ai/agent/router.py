from enum import Enum


class Intent(str, Enum):
    CODING = "coding"
    GENERAL = "general"
    LIVE_INFORMATION = "live_information"
    KNOWLEDGE = "knowledge"
    TOOL_REQUIRED = "tool_required"


class AgentRouter:
    """Routes user requests to the appropriate DevActive capability."""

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

    CODING_KEYWORDS = {
        "python",
        "javascript",
        "typescript",
        "golang",
        "go code",
        "fastapi",
        "sql",
        "sqlalchemy",
        "react",
        "nextjs",
        "next.js",
        "debug",
        "bug",
        "error",
        "exception",
        "function",
        "class",
        "api",
        "database",
        "code",
        "programming",
        "algorithm",
        "git",
        "docker",
    }

    def classify(self, message: str) -> Intent:
        text = message.lower().strip()

        if self._contains(text, self.TOOL_KEYWORDS):
            return Intent.TOOL_REQUIRED

        if self._contains(text, self.LIVE_KEYWORDS):
            return Intent.LIVE_INFORMATION

        if self._contains(text, self.CODING_KEYWORDS):
            return Intent.CODING

        return Intent.GENERAL

    @staticmethod
    def _contains(text: str, keywords: set[str]) -> bool:
        return any(keyword in text for keyword in keywords)


agent_router = AgentRouter()