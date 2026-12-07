import asyncio
import random
import logging
import os
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

# Токен бота берется из переменных окружения (мы настроим это в Railway)
TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise ValueError("Не задан BOT_TOKEN!")

bot = Bot(token=TOKEN)
dp = Dispatcher()

# Наша "мини-база данных" в памяти (сбрасывается при перезапуске)
# Формат: {chat_id: {"phone": "+888...", "code": "12345", "status": "assigned"}}
USERS_DB = {}

async def generate_unique_phone():
    """Генерирует уникальный номер +888 + 8 случайных цифр"""
    while True:
        # Генерируем 8 случайных цифр
        digits = ''.join([str(random.randint(0, 9)) for _ in range(8)])
        phone = f"+888{digits}"
        
        # Проверяем, нет ли такого номера у кого-то еще
        if not any(user["phone"] == phone for user in USERS_DB.values()):
            return phone

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    chat_id = message.chat.id
    
    # Если пользователь уже есть в базе
    if chat_id in USERS_DB:
        await message.answer(
            f"Ты уже зарегистрирован!\nТвой номер: `{USERS_DB[chat_id]['phone']}`\n\n"
            f"Возвращайся в приложение и вводи его.",
            parse_mode="Markdown"
        )
        return

    # Создаем нового пользователя
    phone = await generate_unique_phone()
    USERS_DB[chat_id] = {
        "phone": phone,
        "code": None,
        "status": "assigned"
    }

    # Создаем кнопку, чтобы было удобно копировать
    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Скопировать номер", callback_data="copy_phone")

    await message.answer(
        f"✅ Отлично! Я выдал тебе внутренний номер:\n\n"
        f"`{phone}`\n\n"
        f"Теперь открывай наше приложение (клон Телеграма), вводи этот номер. "
        f"Я пришлю сюда код подтверждения.",
        parse_mode="Markdown",
        reply_markup=builder.as_markup()
    )

@dp.callback_query(lambda c: c.data == "copy_phone")
async def process_copy_phone(callback: types.CallbackQuery):
    await callback.answer("Номер скопирован! (Выдели его пальцем)")

async def main():
    logging.basicConfig(level=logging.INFO)
    print("Бот запущен и готов выдавать номера!")
    # Запускаем бота
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
