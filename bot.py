import asyncio
import random
import logging
import os
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import uvicorn
import json

# --- НАСТРОЙКИ ---
TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise ValueError("Не задан BOT_TOKEN!")

bot = Bot(token=TOKEN)
dp = Dispatcher()

# Наша база данных теперь будет сохраняться в файл, чтобы не теряться
DB_FILE = "users_db.json"

def load_db():
    if os.path.exists(DB_FILE):
        with open(DB_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_db(data):
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

USERS_DB = load_db()

# --- БОТ (TELEGRAM) ---
async def generate_unique_phone():
    while True:
        digits = ''.join([str(random.randint(0, 9)) for _ in range(8)])
        phone = f"+888{digits}"
        # Проверяем, нет ли такого номера у кого-то еще
        if not any(user.get("phone") == phone for user in USERS_DB.values()):
            return phone

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    chat_id = str(message.chat.id)
    
    if chat_id in USERS_DB:
        await message.answer(
            f"Ты уже зарегистрирован!\nТвой номер: `{USERS_DB[chat_id]['phone']}`\n\n"
            f"Возвращайся в приложение и вводи его.",
            parse_mode="Markdown"
        )
        return

    phone = await generate_unique_phone()
    USERS_DB[chat_id] = {
        "phone": phone,
        "code": None,
        "status": "assigned"
    }
    save_db(USERS_DB)

    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Скопировать номер", callback_data="copy_phone")

    await message.answer(
        f"✅ Отлично! Я выдал тебе внутренний номер:\n\n"
        f"`{phone}`\n\n"
        f"Теперь открывай наше приложение, вводи этот номер. "
        f"Я пришлю сюда код подтверждения.",
        parse_mode="Markdown",
        reply_markup=builder.as_markup()
    )

@dp.callback_query(lambda c: c.data == "copy_phone")
async def process_copy_phone(callback: types.CallbackQuery):
    await callback.answer("Номер скопирован! (Выдели его пальцем)")

# --- API (ДЛЯ БУДУЩЕГО ПРИЛОЖЕНИЯ) ---
app = FastAPI(title="Clone Telegram API")

class PhoneRequest(BaseModel):
    phone: str

class VerifyRequest(BaseModel):
    phone: str
    code: str

@app.post("/api/auth/send-code")
async def api_send_code(req: PhoneRequest):
    # Ищем пользователя по номеру телефона в базе
    chat_id = None
    for cid, data in USERS_DB.items():
        if data["phone"] == req.phone:
            chat_id = cid
            break
            
    if not chat_id:
        raise HTTPException(status_code=404, detail="Номер не найден. Сначала запустите бота в Telegram.")
        
    # Генерируем 5-значный код
    code = str(random.randint(10000, 99999))
    USERS_DB[chat_id]["code"] = code
    save_db(USERS_DB)
    
    # Отправляем код в Телеграм
    try:
        await bot.send_message(
            chat_id=int(chat_id), 
            text=f"🔐 Код подтверждения для входа:\n\n**{code}**\n\n(Никому не сообщайте его)",
            parse_mode="Markdown"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail="Не удалось отправить код в Telegram.")
        
    return {"status": "ok", "message": "Код отправлен в Telegram"}

@app.post("/api/auth/verify-code")
async def api_verify_code(req: VerifyRequest):
    chat_id = None
    for cid, data in USERS_DB.items():
        if data["phone"] == req.phone:
            chat_id = cid
            break
            
    if not chat_id:
         raise HTTPException(status_code=404, detail="Номер не найден")
         
    if USERS_DB[chat_id]["code"] != req.code:
        raise HTTPException(status_code=400, detail="Неверный код")
        
    # Стираем код после успешного входа
    USERS_DB[chat_id]["code"] = None
    save_db(USERS_DB)
    
    return {"status": "ok", "message": "Успешный вход!", "user_phone": req.phone}

# Запуск двух систем одновременно (Бот + API)
async def main():
    logging.basicConfig(level=logging.INFO)
    print("Запуск бота и API...")
    
    # Запускаем веб-сервер на порту, который дает Railway
    port = int(os.getenv("PORT", 8000))
    config = uvicorn.Config(app, host="0.0.0.0", port=port, log_level="info")
    server = uvicorn.Server(config)
    
    # Запускаем бота и сервер параллельно
    await asyncio.gather(
        dp.start_polling(bot),
        server.serve()
    )

if __name__ == "__main__":
    asyncio.run(main())
