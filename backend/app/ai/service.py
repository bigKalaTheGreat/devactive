class AIService:
    """Service responsible for generating AI assistant responses."""

    async def generate_response(self, message: str) -> str:
        """Generate a response to a user message."""

        return f"AI response to: {message}"


ai_service = AIService()