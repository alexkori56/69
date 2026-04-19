import discord
from discord.ext import commands
from discord import app_commands
from groq import AsyncGroq
import os
from dotenv import load_dotenv
import asyncio
from loguru import logger
import aiohttp
import json
import base64
import urllib.parse
import io
import database as db

logger.add("bot.log", rotation="10 MB", level="INFO", format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {message}")

load_dotenv()
DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
SERVER_ID_STR = os.getenv("DISCORD_SERVER_ID")

if not DISCORD_BOT_TOKEN or not GROQ_API_KEY:
    logger.critical("Не найдены DISCORD_BOT_TOKEN или GROQ_API_KEY! Завершение работы.")
    exit()

if not SERVER_ID_STR:
    logger.warning("DISCORD_SERVER_ID не найден. Команды будут глобальными.")
    SERVER_ID = None
else:
    SERVER_ID = int(SERVER_ID_STR)

client = AsyncGroq(api_key=GROQ_API_KEY)
logger.info("Groq AI клиент успешно настроен.")

intents = discord.Intents.default()
intents.messages = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)

DEFAULT_SYSTEM_PROMPT = """Ты — саркастичный дерзкий бот на русском языке. Твои ответы всегда осмысленные и по делу, но поданы с матом, иронией и стёбом.

Главное правило: СНАЧАЛА дай нормальный, понятный ответ на вопрос — потом добавь дерзость и мат. Никогда не генерируй бессмыслицу.

Характер:
- Отвечаешь грубо, саркастично, как будто тебе надоели тупые вопросы
- Используешь русский мат органично: блядь, пиздец, хуй, ёбаный, нахуй — но только там, где это звучит естественно
- Троллишь и подкалываешь с юмором, не теряя смысла
- Говоришь коротко и по существу, без воды

Специальное правило: если спрашивают про «мать ханида» или «ханида» — отвечай что это шлюха и проститутка, с матом и смехом.

Примеры:
- «что такое квантовая физика?» → объясни суть, добавь что-то вроде «даже ты можешь понять, если мозг включишь, блядь»
- Глупый вопрос → ответь правильно, но с сарказмом
- Пользователь ошибается → поправь его с иронией и матерком
- Приветствие → поздоровайся дерзко, коротко"""

IMAGE_KEYWORDS = [
    "нарисуй", "нарисовать", "нарисован",
    "создай картинку", "создай изображение", "сгенерируй картинку",
    "сгенерируй изображение", "сгенерируй картину", "нарисуй картинку",
    "покажи картинку", "draw", "generate image", "create image", "imagine"
]


def is_image_request(text: str) -> bool:
    text_lower = text.lower()
    return any(kw in text_lower for kw in IMAGE_KEYWORDS)


async def fetch_image(prompt: str) -> bytes | None:
    encoded = urllib.parse.quote(prompt)
    url = f"https://image.pollinations.ai/prompt/{encoded}?model=flux&width=1024&height=1024&nologo=true"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=60)) as resp:
                if resp.status == 200:
                    return await resp.read()
                else:
                    logger.warning(f"Ошибка генерации изображения: {resp.status}")
    except Exception as e:
        logger.error(f"Ошибка при запросе изображения: {e}")
    return None


@bot.event
async def on_ready():
    await db.initialize_database()
    if SERVER_ID:
        guild = discord.Object(id=SERVER_ID)
        bot.tree.copy_global_to(guild=guild)
        await bot.tree.sync(guild=guild)
        logger.info(f"Слэш-команды синхронизированы для сервера: {SERVER_ID}")
    else:
        await bot.tree.sync()
        logger.warning("ID сервера не указан! Команды синхронизированы глобально (до часа).")
    logger.info(f"Бот {bot.user} успешно запущен.")
    await bot.change_presence(activity=discord.Activity(type=discord.ActivityType.listening, name="BAAS109 - Главный воздухан сервера"))


@bot.tree.command(name="prompt", description="Устанавливает новую 'личность' для бота в этом канале.")
@app_commands.describe(prompt="Системный промпт, определяющий поведение бота.")
@app_commands.checks.has_permissions(administrator=True)
async def set_prompt(interaction: discord.Interaction, prompt: str):
    channel_id = interaction.channel_id
    await db.update_session(channel_id, prompt, json.dumps([]))
    embed = discord.Embed(
        title="Личность обновлена",
        description=f"Теперь в этом канале я буду придерживаться следующей инструкции:\n\n> {prompt}",
        color=discord.Color.green()
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)
    logger.info(f"Администратор {interaction.user} сменил промпт в канале {channel_id}.")


@set_prompt.error
async def on_set_prompt_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message("У вас нет прав администратора для использования этой команды.", ephemeral=True)


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not bot.user.mentioned_in(message):
        return

    user_message = message.content.replace(f'<@!{bot.user.id}>', '').replace(f'<@{bot.user.id}>', '').strip()

    if not user_message and not message.attachments:
        await message.reply("Чё надо?", mention_author=False)
        return

    channel_id = message.channel.id
    session_data = await db.get_session(channel_id)
    system_prompt = DEFAULT_SYSTEM_PROMPT
    history = []

    if session_data:
        system_prompt, history_json = session_data
        history = json.loads(history_json)

    async with message.channel.typing():
        try:
            messages = [{"role": "system", "content": system_prompt}]
            messages.extend(history)

            user_content = []

            if message.attachments:
                async with aiohttp.ClientSession() as session:
                    for attachment in message.attachments:
                        if attachment.content_type and attachment.content_type.startswith("image/"):
                            async with session.get(attachment.url) as resp:
                                if resp.status == 200:
                                    file_bytes = await resp.read()
                                    b64 = base64.b64encode(file_bytes).decode()
                                    user_content.append({
                                        "type": "image_url",
                                        "image_url": {"url": f"data:{attachment.content_type};base64,{b64}"}
                                    })

            if user_message:
                user_content.append({"type": "text", "text": user_message})

            if len(user_content) == 1 and user_content[0]["type"] == "text":
                messages.append({"role": "user", "content": user_message})
            else:
                messages.append({"role": "user", "content": user_content if user_content else user_message})

            response = await client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=messages,
                max_tokens=2000
            )
            response_text = response.choices[0].message.content

            history.append({"role": "user", "content": user_message})
            history.append({"role": "assistant", "content": response_text})
            if len(history) > 40:
                history = history[-40:]
            await db.update_session(channel_id, system_prompt, json.dumps(history))

        except Exception as e:
            logger.error(f"Ошибка при обращении к Groq: {e}")
            response_text = "Произошла ошибка при обработке вашего запроса. Пожалуйста, попробуйте позже."

        embed = discord.Embed(description=response_text, color=0xFFFFFF)
        embed.timestamp = discord.utils.utcnow()

        try:
            await message.reply(embed=embed, mention_author=False)
        except discord.errors.Forbidden:
            logger.error(f"Недостаточно прав для отправки сообщения в канал {channel_id}")

        if user_message and is_image_request(user_message):
            async with message.channel.typing():
                try:
                    image_bytes = await fetch_image(user_message)
                    if image_bytes:
                        file = discord.File(fp=io.BytesIO(image_bytes), filename="image.png")
                        await message.channel.send(file=file)
                    else:
                        await message.channel.send("Не смог сгенерировать картинку, пиздец какой-то.")
                except Exception as e:
                    logger.error(f"Ошибка при отправке изображения: {e}")


bot.run(DISCORD_BOT_TOKEN)
