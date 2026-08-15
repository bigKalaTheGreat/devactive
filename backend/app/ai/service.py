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
        conversation_history: list[dict],
    ) -> str:
        """Generate an AI response using conversation history and RAG."""

        # -----------------------------------------
        # 1. Retrieve trusted knowledge using RAG
        # -----------------------------------------

        knowledge = rag_service.search(message)

        context = "\n\n".join(knowledge)

        # -----------------------------------------
        # 2. Format previous conversation
        # -----------------------------------------

        history_text = ""

        for item in conversation_history:
            role = item["role"]
            content = item["content"]

            history_text += f"{role}: {content}\n"

        # -----------------------------------------
        # 3. Build the AI prompt
        # -----------------------------------------

        prompt = f"""
You are an expert AI coding assistant.

Your primary job is to help users:

- understand programming concepts
- debug code
- write complete working programs
- explain code step by step
- improve existing code
- design software architectures

You have access to three sources of information:

1. Previous conversation history
2. Retrieved trusted knowledge
3. Your own programming knowledge

Use these sources intelligently.

========================================
PREVIOUS CONVERSATION
========================================

{history_text}

========================================
RETRIEVED TRUSTED KNOWLEDGE
========================================

{context}

========================================
CURRENT USER QUESTION
========================================

{message}

========================================
INSTRUCTIONS
========================================

1. Answer the user's current question directly.

2. Use the previous conversation when it is relevant.

3. Maintain continuity with the user's previous questions.

4. Use retrieved knowledge when it is relevant.

5. Do not blindly follow incorrect information from retrieved
   knowledge.

6. If retrieved knowledge is insufficient, use your own
   programming knowledge.

7. If the user asks for code, provide complete working code.

8. Make code practical and runnable.

9. Explain important parts of the solution.

10. Do not claim that you executed code if you did not execute it.

11. Do not unnecessarily repeat the entire previous conversation.

12. Focus primarily on the current question while using previous
    messages for context.

Provide a helpful and accurate answer.
"""

        # -----------------------------------------
        # 4. Send the prompt to Gemini
        # -----------------------------------------

        interaction = await self.client.aio.interactions.create(
            model="gemini-3.5-flash",
            input=prompt,
        )

        return interaction.output_text


ai_service = AIService()