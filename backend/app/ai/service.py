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

        - conversation summary
        - recent conversation messages
        - RAG knowledge
        - current user message
        """

        # ---------------------------------------------------------
        # 1. Retrieve relevant knowledge from RAG
        # ---------------------------------------------------------

        knowledge = rag_service.search(message)

        context = "\n\n".join(knowledge)

        # ---------------------------------------------------------
        # 2. Build conversation history
        # ---------------------------------------------------------

        conversation_history = ""

        if recent_messages:
            conversation_history = "\n".join(
                f"{item['role'].upper()}: {item['content']}"
                for item in recent_messages
            )

        # ---------------------------------------------------------
        # 3. Handle conversations that do not have a summary yet
        # ---------------------------------------------------------

        summary = conversation_summary or (
            "No conversation summary exists yet."
        )

        # ---------------------------------------------------------
        # 4. Build the AI prompt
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

You have access to four sources of information:

1. CONVERSATION SUMMARY
2. RECENT CONVERSATION MESSAGES
3. RETRIEVED KNOWLEDGE
4. CURRENT USER QUESTION

Use these sources intelligently.

Do not assume that retrieved knowledge is always correct.
Use your own reasoning when necessary.

==================================================
CONVERSATION SUMMARY
==================================================

{summary}


==================================================
RECENT CONVERSATION MESSAGES
==================================================

{conversation_history}


==================================================
RETRIEVED KNOWLEDGE
==================================================

{context}


==================================================
CURRENT USER QUESTION
==================================================

{message}


==================================================
INSTRUCTIONS
==================================================

1. Answer the current user's question directly.

2. Use the conversation summary to maintain long-term
   understanding of the user's project and previous work.

3. Use recent conversation messages to maintain short-term
   conversational context.

4. Use retrieved knowledge when it is relevant.

5. If the user asks for code, provide complete working code
   whenever practical.

6. Make code practical and runnable.

7. Explain important parts of the solution.

8. Do not blindly follow incorrect information from retrieved
   knowledge.

9. If retrieved knowledge is insufficient, use your own
   programming knowledge.

10. Do not claim that you executed code if you did not execute it.

11. Avoid unnecessarily repeating information that the user
    already knows.

12. Maintain continuity with the user's existing project.

13. If the user is continuing a previous coding task, treat the
    conversation summary and recent messages as context for that
    task.
"""

        # ---------------------------------------------------------
        # 5. Ask Gemini
        # ---------------------------------------------------------

        interaction = await self.client.aio.interactions.create(
            model="gemini-3.5-flash",
            input=prompt,
        )

        return interaction.output_text
    async def generate_summary(self, prompt: str) -> str:
        """Generate a concise long-term conversation summary."""

        interaction = await self.client.aio.interactions.create(
            model="gemini-3.5-flash",
            input=prompt,
        )

        return interaction.output_text


ai_service = AIService()