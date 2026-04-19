import aiosqlite
from loguru import logger

DB_FILE = "chatbot.db"

async def initialize_database():
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                channel_id INTEGER PRIMARY KEY,
                system_prompt TEXT NOT NULL,
                history TEXT NOT NULL
            );
        """)
        await db.commit()
        logger.info("База данных успешно инициализирована.")

async def get_session(channel_id: int):
    async with aiosqlite.connect(DB_FILE) as db:
        async with db.execute("SELECT system_prompt, history FROM sessions WHERE channel_id = ?", (channel_id,)) as cursor:
            return await cursor.fetchone()

async def update_session(channel_id: int, system_prompt: str, history: str):
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute(
            "INSERT OR REPLACE INTO sessions (channel_id, system_prompt, history) VALUES (?, ?, ?)",
            (channel_id, system_prompt, history)
        )
        await db.commit()