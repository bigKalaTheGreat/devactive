import asyncio

from app.ai.service import ai_service
from app.ai.agent.router import agent_router
from app.ai.agent.executor import agent_executor
from app.tools.loader import load_tools


async def process_message(message: str) -> str:
    """
    Process one terminal request through DevActive.
    """

    intent = agent_router.classify(message)

    print(
        f"[DevActive] Intent: {intent.value}"
    )

    tool_result = await agent_executor.execute(
        intent,
        message,
    )

    if tool_result is not None:
        return tool_result

    try:
        response = await ai_service.provider.generate(
            message
        )

        return response

    except Exception as exc:
        return f"DevActive error: {exc}"


async def main() -> None:
    print()
    print("======================================")
    print("           DevActive Terminal")
    print("======================================")
    print("Type 'exit' or 'quit' to leave.")
    print()

    while True:

        try:
            message = input(
                "devactive> "
            ).strip()

        except (
            KeyboardInterrupt,
            EOFError,
        ):
            print()
            break

        if not message:
            continue

        if message.lower() in {
            "exit",
            "quit",
        }:
            break

        try:

            response = await process_message(
                message
            )

            print()
            print(response)
            print()

        except Exception as exc:

            print()
            print(
                f"DevActive error: {exc}"
            )
            print()


def cli() -> None:
    # Register all DevActive tools before
    # the terminal starts accepting requests.
    load_tools()

    asyncio.run(main())


if __name__ == "__main__":
    cli()