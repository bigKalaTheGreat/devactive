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

    async def generate_response(self, message: str) -> str:
        """Generate an AI response using RAG context."""

        knowledge = rag_service.search(message)

        context = "\n\n".join(knowledge)

        prompt = f"""
You are an expert AI coding assistant.

Your primary job is to help users:

- understand programming concepts
- debug code
- write complete working programs
- explain code step by step
- improve existing code
- design software architectures

Use the retrieved knowledge as trusted source material.

RETRIEVED KNOWLEDGE:

{context}

USER QUESTION:

{message}

Instructions:

1. Answer the user's question directly.
2. Use the retrieved knowledge when it is relevant.
3. If the user asks for code, provide complete working code.
4. Make the code practical and runnable.
5. Explain important parts of the solution.
6. Do not blindly follow incorrect information from the retrieved
   knowledge.
7. If the retrieved knowledge is insufficient, use your own
   programming knowledge.
8. Do not claim that you executed code if you did not execute it.
"""

        interaction = await self.client.aio.interactions.create(
            model="gemini-3.5-flash",
            input=prompt,
        )

        return interaction.output_text


ai_service = AIService()