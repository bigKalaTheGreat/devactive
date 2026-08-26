from app.ai.agent.router import agent_router
import os

from dotenv import load_dotenv

from app.ai.providers.base import AIProvider
from app.ai.providers.gemini import GeminiProvider
from app.rag.service import rag_service


load_dotenv()


class AIService:
    """
    DevActive AI orchestration layer.

    The service is responsible for assembling:
    - RAG knowledge
    - conversation memory
    - recent conversation
    - user request

    The actual response generation is delegated to an AI provider.

    This allows DevActive to move from Gemini to a local model
    without redesigning the rest of the application.
    """

    def __init__(self):
        self.provider: AIProvider = self._create_provider()

    def _create_provider(self) -> AIProvider:
        """
        Select the active AI provider.

        For now Gemini is the provider because a local model
        is not installed yet.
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
        Generate a response using DevActive's context pipeline.
        """
        intent = agent_router.classify(message)

        # ---------------------------------------------------------
        # 1. Retrieve trusted knowledge
        # ---------------------------------------------------------

        knowledge = rag_service.search(message)

        context = "\n\n".join(knowledge)

        if not context:
            context = "No relevant knowledge was retrieved."

        # ---------------------------------------------------------
        # 2. Long-term memory
        # ---------------------------------------------------------

        summary = conversation_summary or (
            "No previous conversation summary exists."
        )

        # ---------------------------------------------------------
        # 3. Recent conversation
        # ---------------------------------------------------------

        recent_messages = recent_messages or []

        recent_conversation = "\n".join(
            f"{msg['role'].upper()}: {msg['content']}"
            for msg in recent_messages
        )

        if not recent_conversation:
            recent_conversation = (
                "No recent conversation messages available."
            )

        # ---------------------------------------------------------
        # 4. Build DevActive context
        # ---------------------------------------------------------

        prompt = f"""
You are DevActive, an AI coding assistant.

Your purpose is to help users:

- understand programming concepts
- debug code
- write complete working programs
- explain code step by step
- improve existing code
- design software architectures
- work continuously on long-running software projects

You have access to:

1. Long-term conversation memory
2. Recent conversation messages
3. Retrieved trusted knowledge
4. Your underlying reasoning capability

LONG-TERM CONVERSATION MEMORY:

{summary}

RECENT CONVERSATION:

{recent_conversation}

RETRIEVED KNOWLEDGE:

{context}

REQUEST TYPE:

{intent.value}

CURRENT USER MESSAGE:

{message}

Instructions:

1. Answer the current question directly.

2. Maintain continuity with the conversation.

3. Use long-term memory when relevant.

4. Use recent messages when relevant.

5. Use retrieved knowledge when relevant.

6. Do not blindly trust retrieved knowledge if it conflicts
   with established facts.

7. If the retrieved knowledge is insufficient, use your
   reasoning and programming knowledge.

8. If the user asks for code, provide practical,
   complete, runnable code when appropriate.

9. Explain important parts clearly.

10. Do not claim that you executed code unless you actually did.

11. Do not unnecessarily repeat information already known.

12. If the user is continuing an existing development task,
    continue from the existing architecture instead of
    starting over.

13. Keep the answer focused on the user's request.
14. Use the REQUEST TYPE to determine what capabilities should
    eventually be used to answer the request.

15. For LIVE_INFORMATION requests, do not invent current facts.
    DevActive will eventually use a live information tool.

16. For TOOL_REQUIRED requests, identify the tool that would
    be appropriate before attempting the task.

17. For CODING requests, prioritize accurate technical reasoning,
    teaching, debugging, and practical implementation.
"""

        # ---------------------------------------------------------
        # 5. Generate through the selected provider
        # ---------------------------------------------------------

        return await self.provider.generate(prompt)

    async def generate_summary(
        self,
        text: str,
    ) -> str:
        """
        Generate a long-term conversation summary.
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