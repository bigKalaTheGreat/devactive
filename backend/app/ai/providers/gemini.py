import os

from google import genai

from app.ai.providers.base import AIProvider


class GeminiProvider(AIProvider):
    """Gemini provider used as a temporary external fallback."""

    def __init__(self):
        api_key = os.getenv("GEMINI_API_KEY")

        if not api_key:
            raise ValueError(
                "GEMINI_API_KEY is not set in the environment."
            )

        self.client = genai.Client(api_key=api_key)

    async def generate(self, prompt: str) -> str:
        interaction = await self.client.aio.interactions.create(
            model="gemini-3.5-flash",
            input=prompt,
        )

        return interaction.output_text