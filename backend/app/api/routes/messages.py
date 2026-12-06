from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.database.models import Conversation, EngineeringExperience, Message
from app.security.dependencies import get_current_user
from app.users.types import BaseUser
from app.messages.types import MessageCreate
from app.ai.service import ai_service
from app.conversations.context import conversation_context_service
from app.conversations.summarizer import conversation_summarizer


router = APIRouter(
    prefix="/conversations",
    tags=["Messages"],
)


@router.post("/{conversation_id}/messages")
async def create_message(
    conversation_id: int,
    message_data: MessageCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    # ---------------------------------------------------------
    # 1. Make sure the conversation belongs to the current user
    # ---------------------------------------------------------

    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == current_user.id,
        )
    )

    conversation = result.scalar_one_or_none()

    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found",
        )

    # ---------------------------------------------------------
    # 2. Validate optional experience link (project-aware chat)
    # ---------------------------------------------------------

    experience = None
    if message_data.experience_id is not None:
        exp_result = await db.execute(
            select(EngineeringExperience).where(
                EngineeringExperience.id == message_data.experience_id,
                EngineeringExperience.user_id == current_user.id,
            )
        )
        experience = exp_result.scalar_one_or_none()
        if experience is None:
            raise HTTPException(
                status_code=404,
                detail="Engineering experience not found.",
            )

    # ---------------------------------------------------------
    # 3. Save the user's message
    # ---------------------------------------------------------

    user_message = Message(
        conversation_id=conversation.id,
        role="user",
        content=message_data.content,
        experience_id=message_data.experience_id,
    )

    db.add(user_message)

    await db.commit()
    await db.refresh(user_message)

    # ---------------------------------------------------------
    # 3. Get conversation memory
    # ---------------------------------------------------------

    conversation_context = (
        await conversation_context_service.get_context(
            conversation_id=conversation.id,
            db=db,
        )
    )

    # ---------------------------------------------------------
    # 4. Generate AI response using memory
    # ---------------------------------------------------------

    ai_response = await ai_service.generate_response(
        message=message_data.content,
        conversation_summary=conversation_context["summary"],
        recent_messages=conversation_context["messages"],
    )

    # ---------------------------------------------------------
    # 5. Save AI response
    # ---------------------------------------------------------

    assistant_message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=ai_response,
        experience_id=message_data.experience_id,
    )

    db.add(assistant_message)

    await db.commit()
    await db.refresh(assistant_message)
    if await conversation_summarizer.should_summarize(
        conversation.id,
        db,
    ):
        await conversation_summarizer.summarize(
            conversation,
            db,
        )    
    # ---------------------------------------------------------
    # 6. Return both messages
    # ---------------------------------------------------------

    return {
        "user_message": {
            "id": user_message.id,
            "conversation_id": user_message.conversation_id,
            "role": user_message.role,
            "content": user_message.content,
            "created_at": user_message.created_at,
            "experience_id": user_message.experience_id,
        },
        "assistant_message": {
            "id": assistant_message.id,
            "conversation_id": assistant_message.conversation_id,
            "role": assistant_message.role,
            "content": assistant_message.content,
            "created_at": assistant_message.created_at,
            "experience_id": assistant_message.experience_id,
        },
    }


@router.get("/{conversation_id}/messages")
async def get_messages(
    conversation_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    # ---------------------------------------------------------
    # 1. Make sure the conversation belongs to the current user
    # ---------------------------------------------------------

    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == current_user.id,
        )
    )

    conversation = result.scalar_one_or_none()

    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found",
        )

    # ---------------------------------------------------------
    # 2. Retrieve messages
    # ---------------------------------------------------------

    result = await db.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation.id
        )
        .order_by(Message.created_at.asc())
    )

    messages = result.scalars().all()

    # ---------------------------------------------------------
    # 3. Return messages
    # ---------------------------------------------------------

    return [
        {
            "id": message.id,
            "conversation_id": message.conversation_id,
            "role": message.role,
            "content": message.content,
            "created_at": message.created_at,
            "experience_id": message.experience_id,
        }
        for message in messages
    ]