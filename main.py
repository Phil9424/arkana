# main.py
# ---
# Анонимный бот-приёмная для публикации в канале Telegram.
# Пользователи пишут боту в личку, бот ПЕРЕНОСИТ сообщение в канал,
# не раскрывая автора. Антиспам: одно отправление на пользователя раз в 30 минут.
# Для антиспама используется HMAC-хэш user_id (без хранения исходного ID).
#
# Требует: Python 3.10+, aiogram 3.7+
# Установить зависимости: pip install aiogram==3.*

import time
import hmac
import hashlib
import sqlite3
import asyncio
from dataclasses import dataclass

from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.filters import CommandStart
from aiogram.enums.parse_mode import ParseMode
from aiogram.client.default import DefaultBotProperties

import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# -------------------- Конфигурация --------------------
BOT_TOKEN = os.getenv('BOT_TOKEN')
CHANNEL_ID = os.getenv('CHANNEL_ID', '@gossip_polemica')
HMAC_SECRET = os.getenv('HMAC_SECRET', 'super_secret_key_change_me')

# -------------------- Хранилище антиспама --------------------
DB_PATH = "ratelimit.db"
RATE_SECONDS = 15 * 60  # 30 минут

db = sqlite3.connect(DB_PATH)
db.execute(
    """
    CREATE TABLE IF NOT EXISTS ratelimits (
        id_hash TEXT PRIMARY KEY,
        next_allowed_at INTEGER NOT NULL
    )
    """
)
db.commit()

bot = Bot(
    BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)
dp = Dispatcher()

# -------------------- Утилиты --------------------

def hash_user_id(user_id: int) -> str:
    """Возвращает стабильный HMAC-SHA256 хэш для данного user_id.
    Это позволяет ограничивать частоту без хранения исходного ID."""
    return hmac.new(HMAC_SECRET.encode(), str(user_id).encode(), hashlib.sha256).hexdigest()

@dataclass
class RateResult:
    allowed: bool
    next_allowed_at: int


def check_and_bump_rate_limit(user_id: int) -> RateResult:
    h = hash_user_id(user_id)
    now = int(time.time())
    row = db.execute("SELECT next_allowed_at FROM ratelimits WHERE id_hash=?", (h,)).fetchone()
    if not row or now >= row[0]:
        next_allowed = now + RATE_SECONDS
        db.execute(
            "INSERT OR REPLACE INTO ratelimits (id_hash, next_allowed_at) VALUES (?, ?)",
            (h, next_allowed),
        )
        db.commit()
        return RateResult(True, next_allowed)
    return RateResult(False, row[0])

# -------------------- Хендлеры --------------------

@dp.message(CommandStart())
async def start(m: Message):
    text = (
        "Привет! Это анонимная приёмная сплетен polemica mafia 😈 \n\n"
        "Напиши сюда свою сплетню текстом или пришли медиа (фото/видео/голос/документ/стикер) — я опубликую в канале.\n"
        "Ограничение анти-спам: одно отправление раз в 15 минут.\n\n"
        "Автор нигде не указывается, а также сам админ не видит отправителя. Все полностью анонимно. Сообщение сразу напрямую публикуется в канал."
    )
    await m.answer(text, disable_web_page_preview=True)


@dp.message(
    F.text | F.caption | F.photo | F.video | F.voice | F.animation | F.document | F.audio | F.sticker
)
async def handle_submission(m: Message):
    # Проверка антиспама
    rate = check_and_bump_rate_limit(m.from_user.id)
    if not rate.allowed:
        wait = max(0, rate.next_allowed_at - int(time.time()))
        mins, secs = divmod(wait, 60)
        return await m.reply(f"Слишком часто. Можно снова через {mins} мин {secs} сек.")

    # Определяем, есть ли медиа
    has_media = any(
        [m.photo, m.video, m.voice, m.animation, m.document, m.audio, m.sticker]
    )
    has_text = bool(m.text) or bool(m.caption)

    if not has_media and not has_text:
        return await m.reply("Отправь текст или медиа.")

    try:
        if has_media:
            # Клонируем исходное сообщение в канал без заголовка «переслано» и без автора
            await bot.copy_message(chat_id=CHANNEL_ID, from_chat_id=m.chat.id, message_id=m.message_id)
        else:
            # Публикация текста (добавим простой префикс)
            text = m.text or m.caption or ""
            decorated = f"🗣️ \n{text}"
            await bot.send_message(CHANNEL_ID, decorated, disable_web_page_preview=True)
        await m.reply("Опубликовано ✅")
    except Exception as e:
        # Наиболее частая причина — у бота нет прав постинга в канале
        await m.reply(
            "Не удалось опубликовать. Проверь, что бот — админ канала с правом «Публиковать сообщения»."
        )
        # Для диагностики в логах
        print("[publish_error]", repr(e))


async def main():
    print("[bot] Запуск…")
    await dp.start_polling(bot, allowed_updates=["message"])  # только сообщения


if __name__ == "__main__":
    import nest_asyncio
    nest_asyncio.apply()
    asyncio.get_event_loop().run_until_complete(main())