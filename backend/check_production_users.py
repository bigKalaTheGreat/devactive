import asyncio
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(".env.render"), override=True)

from sqlalchemy import select, func
from app.database.connection import AsyncSessionLocal
from app.database.models import User


async def main():
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(func.count()).select_from(User)
        )
        print("Users in configured database:", result.scalar_one())


if __name__ == "__main__":
    asyncio.run(main())
