import asyncio

from app.database.connection import AsyncSessionLocal
from app.conversations.context import conversation_context_service


async def run_context_test():
    async with AsyncSessionLocal() as db:
        context = await conversation_context_service.get_context(
            10,
            db,
        )

        print("SUMMARY:")
        print(context["summary"])

        print("\nRECENT MESSAGES:")

        for message in context["messages"]:
            print(
                f'{message["role"]}: {message["content"]}'
            )


if __name__ == "__main__":
    asyncio.run(run_context_test())