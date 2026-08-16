import os

from dotenv import load_dotenv
from google import genai

from app.rag.service import rag_service


load_dotenv()


class AIService:
    """Service responsible for generating AI assistant responses."""

    def __init__(self):
        api_key = os.getenv("GEMINI_API_KEY")

        if not api_key:
            raise ValueError(
                "GEMINI_API_KEY is not set in the environment."
            )

        self.client = genai.Client(
            api_key=api_key
        )

    async def generate_response(
        self,
        message: str,
        conversation_summary: str | None = None,
        recent_messages: list[dict] | None = None,
    ) -> str:
        """
        Generate an AI response using:

        1. Conversation summary
        2. Recent conversation messages
        3. RAG knowledge
        4. Current user message
        """

        # ---------------------------------------------------------
        # 1. Get relevant knowledge from RAG
        # ---------------------------------------------------------

        knowledge = rag_service.search(message)

        context = "\n\n".join(knowledge)

        # ---------------------------------------------------------
        # 2. Prepare long-term conversation memory
        # ---------------------------------------------------------

        summary = conversation_summary or (
            "No previous conversation summary exists."
        )

        # ---------------------------------------------------------
        # 3. Prepare recent messages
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
        # 4. Build prompt
        # ---------------------------------------------------------

        prompt = f"""
You are an expert AI coding assistant.

Your primary job is to help users:

- understand programming concepts
- debug code
- write complete working programs
- explain code step by step
- improve existing code
- design software architectures
- work continuously on long-running software projects

You have access to several types of information.

LONG-TERM CONVERSATION MEMORY:

{summary}

This memory contains important information from older parts
of the conversation.

RECENT CONVERSATION:

{recent_conversation}

These are the most recent messages and should be used to
understand the immediate context.

RETRIEVED KNOWLEDGE:

{context}

This information comes from the application's trusted
knowledge base.

CURRENT USER MESSAGE:

{message}

Instructions:

1. Answer the user's current question directly.

2. Use the long-term conversation memory when it is relevant.

3. Use the recent conversation messages when they provide
   immediate context.

4. Use retrieved RAG knowledge when it is relevant.

5. Maintain continuity with the user's existing project.

6. Do not unnecessarily repeat information that is already
   known from the conversation.

7. If the user asks for code, provide complete working code
   when appropriate.

8. Make code practical and runnable.

9. Explain important parts of the solution clearly.

10. Do not blindly follow incorrect information from retrieved
    knowledge.

11. If retrieved knowledge is insufficient, use your own
    programming knowledge.

12. Do not claim that you executed code if you did not execute it.

13. If the user is continuing a previous task, continue from
    the existing context instead of starting from scratch.

14. Keep the response focused on the user's request.
"""

        # ---------------------------------------------------------
        # 5. Ask Gemini for the response
        # ---------------------------------------------------------

        interaction = await self.client.aio.interactions.create(
            model="gemini-3.5-flash",
            input=prompt,
        )

        return interaction.output_text

    async def generate_summary(
        self,
        text: str,
    ) -> str:
        """
        Generate a concise long-term summary of conversation
        information.
        """

        prompt = f"""
You are a conversation memory system for an AI coding assistant.

Summarize the following conversation information into a concise
long-term memory.

Preserve important information such as:

- user's project
- technologies being used
- important decisions
- problems encountered
- solutions already implemented
- database structure
- APIs
- architecture
- coding preferences
- unfinished tasks
- important goals

Remove:

- unnecessary conversational details
- greetings
- repetition
- temporary information
- irrelevant explanations

The summary will be stored in PostgreSQL and used later by
another AI response.

CONVERSATION INFORMATION:

{text}

Return ONLY the concise summary.
"""

        interaction = await self.client.aio.interactions.create(
            model="gemini-3.5-flash",
            input=prompt,
        )

        return interaction.output_text


ai_service = AIService()