from google import genai
from app.ai.providers.base import AIProvider
from app.core.config import settings


class GeminiProvider(AIProvider):
    """Gemini provider used as a temporary external fallback."""

    def __init__(self):
        api_key = settings.gemini_api_key

        if not api_key:
            raise ValueError("GEMINI_API_KEY is not set in the environment.")

        self.client = genai.Client(api_key=api_key)

    async def generate(self, prompt: str) -> str:
        print("[Gemini] Model: gemini-3.5-flash")
        print(f"[Gemini] Prompt length: {len(prompt)} characters")

        try:
            interaction = await self.client.aio.interactions.create(
                model="gemini-3.5-flash-lite",
                input=prompt,
            )

            print("[Gemini] Request successful")
            return interaction.output_text

        except Exception as exc:
            print(f"[Gemini] Error type: {type(exc).__name__}")
            print(f"[Gemini] Error details: {exc}")
            raise