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

# --- HTML ИНТЕРФЕЙС ---
HTML_CONTENT = """
<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <title>OctoGramm</title>
    <style>
        * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
        body { background-color: #17212b; color: #ffffff; display: flex; flex-direction: column; height: 100vh; overflow: hidden; }
        
        .screen { display: none; flex-direction: column; height: 100%; width: 100%; position: absolute; top: 0; left: 0; }
        .screen.active { display: flex; }
        
        .auth-container { display: flex; flex-direction: column; justify-content: center; align-items: center; height: 100%; padding: 20px; }
        .header { display: flex; align-items: center; width: 100%; padding: 15px; position: absolute; top: 0; }
        .back-btn { font-size: 24px; color: #7f91a4; cursor: pointer; }
        h1 { font-size: 22px; margin-bottom: 10px; font-weight: 600; text-align: center; }
        p { color: #7f91a4; font-size: 15px; margin-bottom: 40px; line-height: 1.4; text-align: center; }
        .input-group { position: relative; width: 100%; max-width: 400px; margin-bottom: 20px; }
        .input-label { position: absolute; top: -10px; left: 15px; background-color: #17212b; padding: 0 5px; color: #7f91a4; font-size: 12px; }
        input { width: 100%; padding: 18px 15px; background: transparent; border: 1px solid #2b5278; border-radius: 10px; color: white; font-size: 18px; outline: none; }
        input:focus { border-color: #5288c1; }
        .submit-btn { width: 55px; height: 55px; background: #5288c1; border-radius: 50%; display: flex; align-items: center; justify-content: center; border: none; cursor: pointer; margin-left: auto; margin-top: 10px; }
        .submit-btn svg { width: 24px; height: 24px; fill: none; stroke: white; stroke-width: 2; }
        .error { color: #e53935; font-size: 14px; margin-top: 10px; text-align: center; display: none; }
        
        .main-screen { display: flex; flex-direction: column; height: 100%; background-color: #0e1621; }
        .main-header { padding: 15px; display: flex; justify-content: space-between; align-items: center; background-color: #17212b; border-bottom: 1px solid #242f3d; }
        .main-title { font-size: 20px; font-weight: 600; }
        .chat-list { flex: 1; overflow-y: auto; padding: 10px; }
        .empty-chats { color: #7f91a4; text-align: center; margin-top: 50px; }
        
        .bottom-nav { display: flex; justify-content: space-around; padding: 10px; background-color: #17212b; border-top: 1px solid #242f3d; }
        .nav-item { display: flex; flex-direction: column; align-items: center; color: #7f91a4; cursor: pointer; font-size: 11px; }
        .nav-item.active { color: #5288c1; }
        .nav-icon { font-size: 22px; margin-bottom: 3px; }
        
        .profile-container { padding: 20px; display: flex; flex-direction: column; align-items: center; }
        .avatar { width: 100px; height: 100px; background: #2b5278; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 40px; margin-bottom: 15px; }
        .profile-name { font-size: 20px; font-weight: 600; margin-bottom: 5px; }
        .profile-phone { color: #7f91a4; font-size: 14px; margin-bottom: 20px; }
        .edit-btn { background: #242f3d; color: #5288c1; border: none; padding: 10px 20px; border-radius: 8px; cursor: pointer; font-size: 15px; }
        
        .modal { display: none; position: absolute; top: 0; left: 0; width: 100%; height: 100%; background: #17212b; z-index: 100; flex-direction: column; padding: 20px; }
        .modal.active { display: flex; }
        .modal-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; padding-bottom: 10px; border-bottom: 1px solid #242f3d; }
        .modal-title { font-size: 18px; font-weight: 600; }
        .save-btn { color: #5288c1; background: none; border: none; font-size: 16px; cursor: pointer; font-weight: 600; }
        .form-group { margin-bottom: 15px; }
        .form-group label { display: block; color: #7f91a4; font-size: 13px; margin-bottom: 5px; }
        .form-group input { background: #242f3d; border: 1px solid #242f3d; padding: 12px; }
        .form-group input:focus { border-color: #5288c1; }
    </style>
</head>
<body>
    <div class="screen active" id="screen-auth">
        <div class="header"><span class="back-btn" id="auth-back" style="display:none;">←</span></div>
        <div class="auth-container" id="step-phone">
            <h1>Ваш номер телефона</h1>
            <p>Введите номер, который выдал бот.</p>
            <div class="input-group">
                <span class="input-label">Номер телефона</span>
                <input type="tel" id="phone-input" placeholder="+888" value="+888" autocomplete="off">
            </div>
            <div id="error-phone" class="error"></div>
            <button class="submit-btn" onclick="sendCode()"><svg viewBox="0 0 24 24"><path d="M5 12h14M12 5l7 7-7 7"/></svg></button>
        </div>
        <div class="auth-container" id="step-code" style="display:none;">
            <h1>Введите код</h1>
            <p>Мы отправили код в Telegram.</p>
            <div class="input-group">
                <span class="input-label">Код из Telegram</span>
                <input type="number" id="code-input" placeholder="00000" maxlength="5" style="letter-spacing:10px; text-align:center; font-size:24px; font-weight:bold;">
            </div>
            <div id="error-code" class="error"></div>
            <button class="submit-btn" onclick="verifyCode()"><svg viewBox="0 0 24 24"><path d="M5 12h14M12 5l7 7-7 7"/></svg></button>
        </div>
    </div>

    <div class="screen" id="screen-main">
        <div class="main-screen">
            <div class="main-header">
                <div class="main-title">OctoGramm</div>
                <div style="font-size:20px; cursor:pointer;" onclick="openProfile()">👤</div>
            </div>
            <div class="chat-list" id="chat-list">
                <div class="empty-chats">
                    <h3>Пока нет чатов</h3>
                    <p>Начните общение, создав новый чат.</p>
                </div>
            </div>
            <div class="bottom-nav">
                <div class="nav-item active" onclick="showTab('chats')"><span class="nav-icon">💬</span>Чаты</div>
                <div class="nav-item" onclick="showTab('contacts')"><span class="nav-icon">👥</span>Контакты</div>
                <div class="nav-item" onclick="showTab('settings')"><span class="nav-icon">⚙️</span>Настройки</div>
                <div class="nav-item" onclick="openProfile()"><span class="nav-icon">👤</span>Профиль</div>
            </div>
        </div>
    </div>

    <div class="screen" id="screen-profile">
        <div class="header"><span class="back-btn" onclick="closeProfile()">←</span></div>
        <div class="profile-container">
            <div class="avatar" id="profile-avatar">👤</div>
            <div class="profile-name" id="profile-name">Имя не задано</div>
            <div class="profile-phone" id="profile-phone">+888...</div>
            <div class="profile-phone" id="profile-username" style="color:#5288c1;"></div>
            <button class="edit-btn" onclick="openEditModal()">Редактировать профиль</button>
        </div>
    </div>

    <div class="modal" id="modal-edit">
        <div class="modal-header">
            <div class="modal-title">Редактировать</div>
            <button class="save-btn" onclick="saveProfile()">Сохранить</button>
            <span class="back-btn" onclick="closeEditModal()">✕</span>
        </div>
        <div class="form-group">
            <label>Имя</label>
            <input type="text" id="edit-first-name" placeholder="Имя">
        </div>
        <div class="form-group">
            <label>Фамилия</label>
            <input type="text" id="edit-last-name" placeholder="Фамилия">
        </div>
        <div class="form-group">
            <label>Имя пользователя (юзернейм)</label>
            <input type="text" id="edit-username" placeholder="username">
        </div>
        <div class="form-group">
            <label>О себе</label>
            <input type="text" id="edit-bio" placeholder="Немного о себе">
        </div>
        <div class="error" id="modal-error"></div>
    </div>

    <script>
        let currentPhone = "";
        let userData = {};

        async function sendCode() {
            const phone = document.getElementById('phone-input').value.trim();
            const err = document.getElementById('error-phone');
            if (phone.length < 11) { showError(err, "Введите полный номер"); return; }
            err.style.display = 'none';
            try {
                const res = await fetch('/api/auth/send-code', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({phone: phone}) });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail);
                currentPhone = phone;
                document.getElementById('step-phone').style.display = 'none';
                document.getElementById('step-code').style.display = 'flex';
                document.getElementById('auth-back').style.display = 'block';
            } catch (e) { showError(err, e.message); }
        }

        async function verifyCode() {
            const code = document.getElementById('code-input').value.trim();
            const err = document.getElementById('error-code');
            if (code.length !== 5) { showError(err, "Код должен быть из 5 цифр"); return; }
            err.style.display = 'none';
            try {
                const res = await fetch('/api/auth/verify-code', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({phone: currentPhone, code: code}) });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail);
                userData = data.user;
                document.getElementById('screen-auth').classList.remove('active');
                document.getElementById('screen-main').classList.add('active');
                updateProfileUI();
            } catch (e) { showError(err, e.message); }
        }

        document.getElementById('auth-back').onclick = () => {
            document.getElementById('step-phone').style.display = 'flex';
            document.getElementById('step-code').style.display = 'none';
            document.getElementById('auth-back').style.display = 'none';
        };

        function showError(el, text) { el.innerText = text; el.style.display = 'block'; }

        function openProfile() {
            document.getElementById('screen-main').classList.remove('active');
            document.getElementById('screen-profile').classList.add('active');
        }
        function closeProfile() {
            document.getElementById('screen-profile').classList.remove('active');
            document.getElementById('screen-main').classList.add('active');
        }
        function showTab(tab) { alert("Раздел в разработке: " + tab); }

        function updateProfileUI() {
            document.getElementById('profile-phone').innerText = userData.phone;
            document.getElementById('profile-username').innerText = userData.username ? '@' + userData.username : '';
            let fullName = (userData.first_name || '') + ' ' + (userData.last_name || '');
            document.getElementById('profile-name').innerText = fullName.trim() || "Имя не задано";
        }

        function openEditModal() {
            document.getElementById('edit-first-name').value = userData.first_name || '';
            document.getElementById('edit-last-name').value = userData.last_name || '';
            document.getElementById('edit-username').value = userData.username || '';
            document.getElementById('edit-bio').value = userData.bio || '';
            document.getElementById('modal-error').style.display = 'none';
            document.getElementById('modal-edit').classList.add('active');
        }
        function closeEditModal() {
            document.getElementById('modal-edit').classList.remove('active');
        }

        async function saveProfile() {
            const username = document.getElementById('edit-username').value.trim();
            const firstName = document.getElementById('edit-first-name').value.trim();
            const lastName = document.getElementById('edit-last-name').value.trim();
            const bio = document.getElementById('edit-bio').value.trim();
            const err = document.getElementById('modal-error');

            if (username && !/^[a-zA-Z0-9_]{5,32}$/.test(username)) {
                err.innerText = "Юзернейм: 5-32 символа, латиница, цифры, _";
                err.style.display = 'block'; return;
            }

            try {
                const res = await fetch('/api/user/profile/update', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({phone: currentPhone, username: username, first_name: firstName, last_name: lastName, bio: bio})
                });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail);
           
