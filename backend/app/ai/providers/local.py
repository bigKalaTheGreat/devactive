from app.ai.providers.base import AIProvider


class LocalProvider(AIProvider):

    def __init__(self):
        self.model = None

    async def generate(self, prompt: str) -> str:
        raise RuntimeError(
            "DevActive local AI is not configured yet. "
            "Install or configure a local inference engine "
            "before using AI_PROVIDER=local."
        )