import asyncio
import random
import logging
import os
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
import uvicorn
import asyncpg

# --- НАСТРОЙКИ ---
TOKEN = os.getenv("BOT_TOKEN")
DB_URL = os.getenv("DATABASE_URL")

if not TOKEN:
    raise ValueError("Не задан BOT_TOKEN!")
if not DB_URL:
    raise ValueError("Не задан DATABASE_URL!")

bot = Bot(token=TOKEN)
dp = Dispatcher()

# --- БАЗА ДАННЫХ ---
async def init_db():
    conn = await asyncpg.connect(DB_URL)
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS users (
            chat_id TEXT PRIMARY KEY,
            phone TEXT UNIQUE,
            code TEXT,
            status TEXT,
            username VARCHAR(32) UNIQUE,
            first_name TEXT,
            last_name TEXT,
            bio TEXT
        )
    ''')
    try:
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR(32) UNIQUE")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS first_name TEXT")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_name TEXT")
        await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS bio TEXT")
    except:
        pass
    await conn.close()

async def get_user_by_phone(phone: str):
    conn = await asyncpg.connect(DB_URL)
    row = await conn.fetchrow('SELECT * FROM users WHERE phone = $1', phone)
    await conn.close()
    return row

async def get_user_by_chat(chat_id: str):
    conn = await asyncpg.connect(DB_URL)
    row = await conn.fetchrow('SELECT * FROM users WHERE chat_id = $1', chat_id)
    await conn.close()
    return row

async def get_user_by_username(username: str):
    conn = await asyncpg.connect(DB_URL)
    row = await conn.fetchrow('SELECT * FROM users WHERE username = $1', username)
    await conn.close()
    return row

async def create_user(chat_id: str, phone: str):
    conn = await asyncpg.connect(DB_URL)
    await conn.execute('INSERT INTO users (chat_id, phone, status) VALUES ($1, $2, $3)', chat_id, phone, 'assigned')
    await conn.close()

async def update_user_profile(phone: str, username: str, first_name: str, last_name: str, bio: str):
    conn = await asyncpg.connect(DB_URL)
    await conn.execute(
        'UPDATE users SET username = $1, first_name = $2, last_name = $3, bio = $4 WHERE phone = $5',
        username, first_name, last_name, bio, phone
    )
    await conn.close()

async def update_code(phone: str, code: str):
    conn = await asyncpg.connect(DB_URL)
    await conn.execute('UPDATE users SET code = $1 WHERE phone = $2', code, phone)
    await conn.close()

async def clear_code(phone: str):
    conn = await asyncpg.connect(DB_URL)
    await conn.execute('UPDATE users SET code = NULL WHERE phone = $1', phone)
    await conn.close()

# --- БОТ ---
async def generate_unique_phone():
    while True:
        digits = ''.join([str(random.randint(0, 9)) for _ in range(8)])
        phone = f"+888{digits}"
        user = await get_user_by_phone(phone)
        if not user:
            return phone

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    chat_id = str(message.chat.id)
    user = await get_user_by_chat(chat_id)
    
    if user:
        await message.answer(
            f"Ты уже зарегистрирован!\nТвой номер: `{user['phone']}`\n\n"
            f"Возвращайся в приложение и вводи его.",
            parse_mode="Markdown"
        )
        return

    phone = await generate_unique_phone()
    await create_user(chat_id, phone)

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

# --- API ---
app = FastAPI(title="Clone Telegram API")

class PhoneRequest(BaseModel):
    phone: str

class VerifyRequest(BaseModel):
    phone: str
    code: str

class ProfileUpdateRequest(BaseModel):
    phone: str
    username: str
    first_name: str
    last_name: str
    bio: str

@app.post("/api/auth/send-code")
async def api_send_code(req: PhoneRequest):
    user = await get_user_by_phone(req.phone)
    if not user:
        raise HTTPException(status_code=404, detail="Номер не найден.")
        
    code = str(random.randint(10000, 99999))
    await update_code(req.phone, code)
    
    try:
        await bot.send_message(
            chat_id=int(user['chat_id']), 
            text=f"🔐 Код подтверждения для входа:\n\n**{code}**\n\n(Никому не сообщайте его)",
            parse_mode="Markdown"
        )
    except:
        raise HTTPException(status_code=500, detail="Не удалось отправить код.")
    return {"status": "ok", "message": "Код отправлен"}

@app.post("/api/auth/verify-code")
async def api_verify_code(req: VerifyRequest):
    user = await get_user_by_phone(req.phone)
    if not user:
         raise HTTPException(status_code=404, detail="Номер не найден")
    if user['code'] != req.code:
        raise HTTPException(status_code=400, detail="Неверный код")
        
    await clear_code(req.phone)
    return {
        "status": "ok", 
        "user": {
            "phone": user['phone'],
            "username": user['username'] or "",
            "first_name": user['first_name'] or "",
            "last_name": user['last_name'] or "",
            "bio": user['bio'] or ""
        }
    }

@app.post("/api/user/profile/update")
async def api_update_profile(req: ProfileUpdateRequest):
    if req.username:
        existing = await get_user_by_username(req.username)
        if existing and existing['phone'] != req.phone:
            raise HTTPException(status_code=400, detail="Этот юзернейм уже занят")
    
    await update_user_profile(req.phone, req.username, req.first_name, req.last_name, req.bio)
    return {"status": "ok", "message": "Профиль обновлен"}

# --- HTML ИНТЕРФЕЙС (ЧИТАЕМ ИЗ ФАЙЛА) ---
@app.get("/", response_class=HTMLResponse)
async def get_index():
    with open("index.html", "r", encoding="utf-8") as f:
        return f.read()

# --- ЗАПУСК ---
async def main():
    logging.basicConfig(level=logging.INFO)
    await init_db()
    port = int(os.getenv("PORT", 8080))
    config = uvicorn.Config(app, host="0.0.0.0", port=port, log_level="info")
    server = uvicorn.Server(config)
    await asyncio.gather(dp.start_polling(bot), server.serve())

if __name__ == "__main__":
    asyncio.run(main())
