from __future__ import annotations

from app.ai.agent.router import Intent
from app.ai.service import ai_service
from app.ai.tools.calculator import calculator_tool
from app.ai.tools.web_search import web_search_tool


class AgentExecutor:
    """Executes DevActive tools based on detected intent."""

    async def execute(
        self,
        intent: Intent,
        message: str,
    ) -> str | None:
        """
        Execute the appropriate tool based on the detected intent.
        """

        print(
            f"[AgentExecutor] Intent: {intent}"
        )

        print(
            f"[AgentExecutor] Message: {message}"
        )

        if intent == Intent.TOOL_REQUIRED:
            return self._execute_tool(message)

        if intent == Intent.LIVE_INFORMATION:
            return await self._execute_live_information(
                message
            )

        return None

    def _execute_tool(
        self,
        message: str,
    ) -> str:
        """
        Execute a deterministic local tool.
        """

        expression = self._extract_expression(
            message
        )

        if not expression:
            return (
                "I identified that this request may "
                "require a tool, but I could not identify "
                "a valid mathematical expression."
            )

        try:
            result = calculator_tool.calculate(
                expression
            )

            return str(result)

        except (
            ValueError,
            ZeroDivisionError,
        ) as exc:

            return (
                f"Tool execution failed: {exc}"
            )

    async def _execute_live_information(
        self,
        message: str,
    ) -> str:
        """
        Retrieve current web information and allow
        the AI provider to synthesize the results.
        """

        query = web_search_tool.clean_query(
            message
        )

        print(
            f"[AgentExecutor] Search query: {query}"
        )

        if not query:
            return (
                "I could not determine what information "
                "to search for."
            )

        try:
            results = await web_search_tool.search(
                query
            )

        except Exception as exc:

            print(
                f"[AgentExecutor] Web search exception: "
                f"{exc}"
            )

            return (
                "DevActive live search failed: "
                f"{exc}"
            )

        print(
            f"[AgentExecutor] Search results: "
            f"{len(results)}"
        )

        if not results:
            return (
                "DevActive could not retrieve live "
                "information from the web at this time."
            )

        web_context = (
            web_search_tool.format_results(
                results
            )
        )

        synthesis_prompt = f"""
You are DevActive, an AI agent with access to
live web search.

The user asked:

{message}

DevActive searched the public web and retrieved
the following sources:

{web_context}

Your task is to answer the user's question using
the retrieved information.

Rules:

1. Use the retrieved sources as evidence.

2. Do not invent facts that are not supported by
   the retrieved information.

3. If the sources do not contain enough information
   to answer the question accurately, say so.

4. Prefer authoritative sources when available.

5. For sports, finance, technology, news, weather,
   politics, or other changing information, make it
   clear that the answer is based on current web
   search results.

6. Give the user a direct, useful answer rather than
   simply listing the search results.

7. Do not mention internal DevActive implementation
   details.

8. Do not claim that you personally browsed the web.
   Say that DevActive retrieved the information.

9. When useful, include the source names or URLs
   supporting the answer.

USER QUESTION:

{message}
"""

        try:
            answer = await ai_service.provider.generate(
                synthesis_prompt
            )

        except Exception as exc:

            print(
                f"[AgentExecutor] AI synthesis failed: "
                f"{exc}"
            )

            # Fall back to the raw sources rather than
            # losing the retrieved live information.
            return web_context

        return answer

    @staticmethod
    def _extract_expression(
        message: str,
    ) -> str | None:
        """
        Extract a mathematical expression from
        a natural-language request.
        """

        text = message.strip()

        if not text:
            return None

        prefixes = (
            "calculate ",
            "compute ",
            "what is ",
            "solve ",
        )

        lowered = text.lower()

        for prefix in prefixes:

            if lowered.startswith(prefix):

                expression = (
                    text[len(prefix):].strip()
                )

                if expression.endswith("?"):
                    expression = (
                        expression[:-1].strip()
                    )

                return expression

        allowed_characters = set(
            "0123456789+-*/().% "
        )

        if all(
            character in allowed_characters
            for character in text
        ):
            return text

        return None


agent_executor = AgentExecutor()
