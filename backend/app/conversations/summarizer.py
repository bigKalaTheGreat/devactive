from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Conversation, Message
from app.ai.service import ai_service


class ConversationSummarizer:
    """Creates and updates long-term conversation summaries."""

    SUMMARY_THRESHOLD = 20
    SUMMARY_BATCH_SIZE = 20

    async def should_summarize(
        self,
        conversation_id: int,
        db: AsyncSession,
    ) -> bool:
        """
        Determine whether enough unsummarized messages exist
        to create or update the conversation summary.
        """

        result = await db.execute(
            select(Conversation.summary_message_id).where(
                Conversation.id == conversation_id
            )
        )

        summary_message_id = result.scalar_one_or_none()

        query = select(Message).where(
            Message.conversation_id == conversation_id
        )

        if summary_message_id is not None:
            query = query.where(
                Message.id > summary_message_id
            )

        result = await db.execute(query)

        messages = result.scalars().all()

        return len(messages) >= self.SUMMARY_THRESHOLD

    async def summarize(
        self,
        conversation: Conversation,
        db: AsyncSession,
    ) -> None:
        """
        Summarize messages that have not yet been included
        in the long-term conversation summary.
        """

        # ---------------------------------------------------------
        # 1. Find messages that have NOT been summarized yet
        # ---------------------------------------------------------

        query = (
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
            )
            .order_by(Message.id.asc())
        )

        if conversation.summary_message_id is not None:
            query = query.where(
                Message.id > conversation.summary_message_id
            )

        result = await db.execute(query)

        unsummarized_messages = result.scalars().all()

        if not unsummarized_messages:
            return

        # ---------------------------------------------------------
        # 2. Only summarize a fixed batch
        # ---------------------------------------------------------

        messages_to_summarize = unsummarized_messages[
            : self.SUMMARY_BATCH_SIZE
        ]

        if not messages_to_summarize:
            return

        # ---------------------------------------------------------
        # 3. Convert messages into text
        # ---------------------------------------------------------

        conversation_text = "\n".join(
            f"{message.role.upper()}: {message.content}"
            for message in messages_to_summarize
        )

        existing_summary = conversation.summary or (
            "No previous conversation summary exists."
        )

        # ---------------------------------------------------------
        # 4. Build summary prompt
        # ---------------------------------------------------------

        prompt = f"""
You are a long-term memory system for an AI coding assistant.

Update the existing conversation summary using the new messages.

The summary will be stored in PostgreSQL and used later to
continue the user's work.

Preserve important information such as:

- user's project
- technologies being used
- important architectural decisions
- problems encountered
- solutions already implemented
- database structure
- APIs
- coding preferences
- unfinished tasks
- important user goals
- important configuration decisions

Do not include unnecessary conversational details.

EXISTING SUMMARY:

{existing_summary}

NEW MESSAGES:

{conversation_text}

Create an updated concise summary.

Return ONLY the updated summary.
"""

        # ---------------------------------------------------------
        # 5. Generate updated summary
        # ---------------------------------------------------------

        summary = await ai_service.generate_summary(prompt)

        # ---------------------------------------------------------
        # 6. Save the summary
        # ---------------------------------------------------------

        conversation.summary = summary

        # The last message included in this summary becomes
        # our checkpoint.
        conversation.summary_message_id = messages_to_summarize[-1].id

        await db.commit()

        await db.refresh(conversation)


conversation_summarizer = ConversationSummarizer()