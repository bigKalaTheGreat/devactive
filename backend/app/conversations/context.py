from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Conversation, Message


class ConversationContextService:
    """Builds the context sent to the AI assistant."""

    RECENT_MESSAGE_LIMIT = 10

    async def get_context(
        self,
        conversation_id: int,
        db: AsyncSession,
    ) -> dict:
        # ---------------------------------------------------------
        # 1. Get the conversation
        # ---------------------------------------------------------

        result = await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id
            )
        )

        conversation = result.scalar_one_or_none()

        if conversation is None:
            return {
                "summary": "",
                "messages": [],
            }

        # ---------------------------------------------------------
        # 2. Get recent messages
        # ---------------------------------------------------------

        result = await db.execute(
            select(Message)
            .where(
                Message.conversation_id == conversation_id
            )
            .order_by(Message.id.desc())
            .limit(self.RECENT_MESSAGE_LIMIT)
        )

        recent_messages = result.scalars().all()

        # We queried newest first, so reverse them before
        # sending them to Gemini.
        recent_messages.reverse()

        # ---------------------------------------------------------
        # 3. Convert messages into a simple structure
        # ---------------------------------------------------------

        messages = [
            {
                "role": message.role,
                "content": message.content,
            }
            for message in recent_messages
        ]

        # ---------------------------------------------------------
        # 4. Return long-term + short-term memory
        # ---------------------------------------------------------

        return {
            "summary": conversation.summary or "",
            "messages": messages,
        }


conversation_context_service = ConversationContextService()