import os

from dotenv import load_dotenv

from app.ai.orchestrator import orchestrator, Decision
from app.ai.providers.base import AIProvider
from app.ai.providers.gemini import GeminiProvider
from app.rag.service import rag_service
from app.tools.executor import tool_executor


load_dotenv()


class AIService:
    """
    DevActive AI orchestration and response-generation service.

    DevActive is designed as a reasoning system that can combine:

    - conversation memory
    - trusted knowledge
    - external tools
    - live information
    - model reasoning

    Gemini is currently the response-generation provider.

    The rest of the architecture remains provider-independent so
    a local model can eventually become the reasoning engine.
    """

    def __init__(self):
        self.provider: AIProvider = self._create_provider()

    def _create_provider(self) -> AIProvider:
        """
        Create the currently configured response provider.
        """

        provider = os.getenv(
            "AI_PROVIDER",
            "gemini",
        ).lower()

        if provider == "gemini":
            return GeminiProvider()

        raise ValueError(
            f"Unsupported AI provider: {provider}"
        )

    async def generate_response(
        self,
        message: str,
        conversation_summary: str | None = None,
        recent_messages: list[dict] | None = None,
    ) -> str:
        """
        Process a user request through DevActive's capability
        pipeline and generate the final response.

        Pipeline:

            User request
                  ↓
            Orchestrator
                  ↓
        ┌─────────┼─────────┐
        ↓         ↓         ↓
       RAG       Tools    Direct
        │         │         │
        └─────────┼─────────┘
                  ↓
              AI Provider
                  ↓
            Final response
        """

        # ---------------------------------------------------------
        # 1. Determine required capability
        # ---------------------------------------------------------

        routing = orchestrator.decide(message)

        print(
            f"[DevActive] Decision: {routing.decision.value} "
            f"| Reason: {routing.reason}"
        )

        # ---------------------------------------------------------
        # 2. Retrieve trusted knowledge
        # ---------------------------------------------------------

        knowledge: list[str] = []

        if routing.decision == Decision.KNOWLEDGE:
            knowledge = rag_service.search(message)

        # ---------------------------------------------------------
        # 3. Execute required tools
        # ---------------------------------------------------------

        tool_results = []

        if routing.decision == Decision.WEB_SEARCH:
            tool_name = getattr(
                routing,
                "tool_name",
                None,
            )

            if tool_name:
                result = await tool_executor.execute(
                    tool_name,
                    query=message,
                )

                tool_results.append(result)

        # ---------------------------------------------------------
        # 4. Prepare knowledge context
        # ---------------------------------------------------------

        context = "\n\n".join(knowledge)

        if not context:
            context = (
                "No relevant trusted knowledge was retrieved."
            )

        # ---------------------------------------------------------
        # 5. Prepare tool context
        # ---------------------------------------------------------

        tool_context_parts = []

        for result in tool_results:

            if result.success:
                tool_context_parts.append(
                    f"""
TOOL: {result.tool_name}

STATUS: SUCCESS

RESULT:

{result.data}
"""
                )

            else:
                tool_context_parts.append(
                    f"""
TOOL: {result.tool_name}

STATUS: FAILED

ERROR:

{result.error}
"""
                )

        tool_context = "\n\n".join(
            tool_context_parts
        )

        if not tool_context:
            tool_context = (
                "No external tools were executed."
            )

        # ---------------------------------------------------------
        # 6. Long-term conversation memory
        # ---------------------------------------------------------

        summary = conversation_summary or (
            "No previous conversation summary exists."
        )

        # ---------------------------------------------------------
        # 7. Recent conversation
        # ---------------------------------------------------------

        recent_messages = recent_messages or []

        recent_conversation = "\n".join(
            f"{msg.get('role', 'user').upper()}: "
            f"{msg.get('content', '')}"
            for msg in recent_messages
        )

        if not recent_conversation:
            recent_conversation = (
                "No recent conversation messages available."
            )

        # ---------------------------------------------------------
        # 8. Build reasoning context
        # ---------------------------------------------------------

        prompt = f"""
You are DevActive.

DevActive is an independent reasoning system designed to
combine knowledge, memory, tools, external information,
and eventually its own reasoning model.

Gemini is currently only the active response-generation
provider.

Do not describe Gemini as DevActive's permanent intelligence.

============================================================
CAPABILITY DECISION
============================================================

DECISION:

{routing.decision.value}

REASON:

{routing.reason}

============================================================
LONG-TERM MEMORY
============================================================

{summary}

============================================================
RECENT CONVERSATION
============================================================

{recent_conversation}

============================================================
TRUSTED KNOWLEDGE
============================================================

{context}

============================================================
TOOL RESULTS
============================================================

{tool_context}

============================================================
CURRENT USER REQUEST
============================================================

{message}

============================================================
REASONING RULES
============================================================

1. Answer the user's current request directly.

2. Maintain continuity with the conversation.

3. Use long-term memory when relevant.

4. Use recent conversation when relevant.

5. Use trusted knowledge when relevant.

6. Use tool results when available.

7. Treat tool results as external evidence.

8. Do not blindly trust tool results.

9. If multiple sources disagree, acknowledge the
   disagreement instead of inventing an answer.

10. Never invent current or live information.

11. If a live-information tool failed, clearly state that
    current information could not be verified.

12. If no external information is required, use your
    reasoning and available knowledge.

13. If the user asks for code, provide practical,
    runnable code when appropriate.

14. When solving programming problems, reason carefully
    about the user's actual problem instead of relying
    only on keywords.

15. Support any programming language the user asks about.
    Do not assume the user only uses Python.

16. Maintain existing project architecture when the user
    is continuing an existing development task.

17. Do not claim to have executed code unless execution
    actually occurred.

18. Do not expose internal orchestration details unless
    the user asks about DevActive's architecture.

19. Keep the final answer focused on the user's request.

============================================================
IMPORTANT
============================================================

The capability decision is only a routing hint.

It is NOT a complete answer.

Use the available context and your reasoning to produce
the best possible response.
"""

        # ---------------------------------------------------------
        # 9. Generate final response
        # ---------------------------------------------------------

        return await self.provider.generate(prompt)

    async def generate_summary(
        self,
        text: str,
    ) -> str:
        """
        Generate long-term conversation memory.

        The summarization model is hidden behind AIProvider
        so the implementation can later move to a local model.
        """

        prompt = f"""
You are DevActive's conversation memory system.

Create a concise long-term memory from the conversation below.

Preserve important information such as:

- user's project
- technologies
- architecture
- important decisions
- problems encountered
- solutions implemented
- database structure
- APIs
- coding preferences
- unfinished tasks
- important goals

Remove:

- greetings
- repetition
- temporary details
- irrelevant explanations

The memory will be stored and used by DevActive later.

CONVERSATION:

{text}

Return ONLY the concise summary.
"""

        return await self.provider.generate(prompt)


ai_service = AIService()