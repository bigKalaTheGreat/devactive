from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Conversation, Message


class ConversationContextService:
    """Builds the context that will be sent to the AI."""

    def __init__(self, recent_message_limit: int = 20):
        self.recent_message_limit = recent_message_limit

    async def get_context(
        self,
        conversation_id: int,
        db: AsyncSession,
    ) -> dict:
        """Retrieve summary and recent messages for a conversation."""

        # Get the conversation
        result = await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id
            )
        )

        conversation = result.scalar_one_or_none()

        if conversation is None:
            return {
                "summary": None,
                "messages": [],
            }

        # Get the most recent messages
        result = await db.execute(
            select(Message)
            .where(
                Message.conversation_id == conversation_id
            )
            .order_by(Message.created_at.desc())
            .limit(self.recent_message_limit)
        )

        messages = result.scalars().all()

        # We queried newest first, but Gemini should receive
        # the conversation in chronological order.
        messages.reverse()

        return {
            "summary": conversation.summary,
            "messages": [
                {
                    "role": message.role,
                    "content": message.content,
                }
                for message in messages
            ],
        }


conversation_context_service = ConversationContextService(
    recent_message_limit=20
)