from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.database.models import Conversation, Message
from app.security.dependencies import get_current_user
from app.users.types import BaseUser
from app.messages.types import MessageCreate
from app.ai.service import ai_service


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
    # -----------------------------------------
    # 1. Find the conversation
    # -----------------------------------------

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

    # -----------------------------------------
    # 2. Load previous conversation messages
    # -----------------------------------------

    result = await db.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation.id
        )
        .order_by(Message.created_at.asc())
    )

    previous_messages = result.scalars().all()

    conversation_history = [
        {
            "role": message.role,
            "content": message.content,
        }
        for message in previous_messages
    ]

    # -----------------------------------------
    # 3. Save the new user message
    # -----------------------------------------

    user_message = Message(
        conversation_id=conversation.id,
        role="user",
        content=message_data.content,
    )

    db.add(user_message)

    await db.commit()
    await db.refresh(user_message)

    # -----------------------------------------
    # 4. Generate AI response
    # -----------------------------------------

    ai_response = await ai_service.generate_response(
        message=message_data.content,
        conversation_history=conversation_history,
    )

    # -----------------------------------------
    # 5. Save AI response
    # -----------------------------------------

    assistant_message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=ai_response,
    )

    db.add(assistant_message)

    await db.commit()
    await db.refresh(assistant_message)

    # -----------------------------------------
    # 6. Return both messages
    # -----------------------------------------

    return {
        "user_message": {
            "id": user_message.id,
            "conversation_id": user_message.conversation_id,
            "role": user_message.role,
            "content": user_message.content,
            "created_at": user_message.created_at,
        },
        "assistant_message": {
            "id": assistant_message.id,
            "conversation_id": assistant_message.conversation_id,
            "role": assistant_message.role,
            "content": assistant_message.content,
            "created_at": assistant_message.created_at,
        },
    }


@router.get("/{conversation_id}/messages")
async def get_messages(
    conversation_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    # -----------------------------------------
    # 1. Verify conversation ownership
    # -----------------------------------------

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

    # -----------------------------------------
    # 2. Get all messages
    # -----------------------------------------

    result = await db.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation.id
        )
        .order_by(Message.created_at.asc())
    )

    messages = result.scalars().all()

    # -----------------------------------------
    # 3. Return messages
    # -----------------------------------------

    return [
        {
            "id": message.id,
            "conversation_id": message.conversation_id,
            "role": message.role,
            "content": message.content,
            "created_at": message.created_at,
        }
        for message in messages
    ]