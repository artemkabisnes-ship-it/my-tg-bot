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
import json

# --- НАСТРОЙКИ ---
TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise ValueError("Не задан BOT_TOKEN!")

bot = Bot(token=TOKEN)
dp = Dispatcher()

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

# --- API ---
app = FastAPI(title="Clone Telegram API")

class PhoneRequest(BaseModel):
    phone: str

class VerifyRequest(BaseModel):
    phone: str
    code: str

@app.post("/api/auth/send-code")
async def api_send_code(req: PhoneRequest):
    chat_id = None
    for cid, data in USERS_DB.items():
        if data["phone"] == req.phone:
            chat_id = cid
            break
            
    if not chat_id:
        raise HTTPException(status_code=404, detail="Номер не найден. Сначала запустите бота в Telegram.")
        
    code = str(random.randint(10000, 99999))
    USERS_DB[chat_id]["code"] = code
    save_db(USERS_DB)
    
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
        
    USERS_DB[chat_id]["code"] = None
    save_db(USERS_DB)
    
    return {"status": "ok", "message": "Успешный вход!", "user_phone": req.phone}

# --- HTML ИНТЕРФЕЙС (ТОЧНАЯ КОПИЯ TELEGRAM) ---
@app.get("/", response_class=HTMLResponse)
async def get_index():
    return """
    <!DOCTYPE html>
    <html lang="ru">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
        <title>OctoGramm</title>
        <style>
            * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
            body { background-color: #17212b; color: #ffffff; display: flex; flex-direction: column; height: 100vh; padding: 20px; }
            
            .header { display: flex; align-items: center; margin-bottom: 30px; margin-top: 10px; }
            .back-btn { font-size: 24px; color: #7f91a4; cursor: pointer; text-decoration: none; }
            
            .content { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; max-width: 400px; margin: 0 auto; width: 100%; }
            
            h1 { font-size: 22px; margin-bottom: 10px; font-weight: 600; text-align: center; }
            p { color: #7f91a4; font-size: 15px; margin-bottom: 40px; line-height: 1.4; text-align: center; }
            
            .input-group { position: relative; width: 100%; margin-bottom: 20px; }
            .input-label { position: absolute; top: -10px; left: 15px; background-color: #17212b; padding: 0 5px; color: #7f91a4; font-size: 12px; transition: 0.2s; }
            
            input { 
                width: 100%; padding: 18px 15px; background: transparent; border: 1px solid #2b5278; 
                border-radius: 10px; color: white; font-size: 18px; outline: none; transition: 0.2s;
            }
            input:focus { border-color: #5288c1; }
            
            .bottom-bar { display: flex; justify-content: flex-end; align-items: center; padding-bottom: 20px; max-width: 400px; margin: 0 auto; width: 100%; }
            .submit-btn { 
                width: 55px; height: 55px; background: #5288c1; border-radius: 50%; 
                display: flex; align-items: center; justify-content: center; 
                border: none; cursor: pointer; transition: 0.2s; box-shadow: 0 4px 12px rgba(0,0,0,0.3);
            }
            .submit-btn:hover { background: #649bd6; }
            .submit-btn svg { width: 24px; height: 24px; fill: none; stroke: white; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
            
            .hidden { display: none !important; }
            .error { color: #e53935; font-size: 14px; margin-top: 10px; text-align: center; width: 100%; }
            
            /* Стили для кода */
            .code-input { letter-spacing: 10px; text-align: center; font-size: 24px; font-weight: bold; }
        </style>
    </head>
    <body>
        <div class="header">
            <span class="back-btn" onclick="goBack()">←</span>
        </div>

        <div class="content" id="step-phone">
            <h1>Ваш номер телефона</h1>
            <p>Пожалуйста, введите номер, который выдал вам бот.</p>
            <div class="input-group">
                <span class="input-label">Номер телефона</span>
                <input type="tel" id="phone-input" placeholder="+888" value="+888" autocomplete="off">
            </div>
            <div id="error-phone" class="error hidden"></div>
        </div>

        <div class="content hidden" id="step-code">
            <h1>Введите код</h1>
            <p>Мы отправили код в Telegram.<br>Введите его ниже.</p>
            <div class="input-group">
                <span class="input-label">Код из Telegram</span>
                <input type="number" id="code-input" class="code-input" placeholder="00000" maxlength="5" autocomplete="off">
            </div>
            <div id="error-code" class="error hidden"></div>
        </div>

        <div class="content hidden" id="step-success">
            <div style="width: 80px; height: 80px; background: #4caf50; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 40px; margin-bottom: 20px;">✓</div>
            <h1>Добро пожаловать!</h1>
            <p>Вы успешно вошли в OctoGramm.<br>Скоро здесь появятся чаты.</p>
        </div>

        <div class="bottom-bar" id="bottom-bar">
            <button class="submit-btn" id="main-btn" onclick="handleSubmit()">
                <svg viewBox="0 0 24 24"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
            </button>
        </div>

        <script>
            let currentStep = 1;
            let currentPhone = "";

            function goBack() {
                if (currentStep === 2) {
                    currentStep = 1;
                    document.getElementById('step-code').classList.add('hidden');
                    document.getElementById('step-phone').classList.remove('hidden');
                    document.getElementById('error-code').classList.add('hidden');
                }
            }

            async function handleSubmit() {
                if (currentStep === 1) {
                    await sendCode();
                } else if (currentStep === 2) {
                    await verifyCode();
                }
            }

            async function sendCode() {
                const phone = document.getElementById('phone-input').value.trim();
                const errDiv = document.getElementById('error-phone');
                const btn = document.getElementById('main-btn');
                
                if (phone.length < 11) { // +888 + 8 цифр
                    showError(errDiv, "Введите полный номер (+888...)");
                    return;
                }

                btn.disabled = true;
                errDiv.classList.add('hidden');

                try {
                    const res = await fetch('/api/auth/send-code', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({phone: phone})
                    });
                    
                    const data = await res.json();
                    if (!res.ok) throw new Error(data.detail || "Ошибка");
                    
                    currentPhone = phone;
                    currentStep = 2;
                    
                    document.getElementById('step-phone').classList.add('hidden');
                    document.getElementById('step-code').classList.remove('hidden');
                    document.getElementById('code-input').focus();
                    
                } catch (e) {
                    showError(errDiv, e.message);
                } finally {
                    btn.disabled = false;
                }
            }

            async function verifyCode() {
                const code = document.getElementById('code-input').value.trim();
                const errDiv = document.getElementById('error-code');
                const btn = document.getElementById('main-btn');
                
                if (code.length !== 5) {
                    showError(errDiv, "Код должен состоять из 5 цифр");
                    return;
                }

                btn.disabled = true;
                errDiv.classList.add('hidden');

                try {
                    const res = await fetch('/api/auth/verify-code', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({phone: currentPhone, code: code})
                    });
                    
                    const data = await res.json();
                    if (!res.ok) throw new Error(data.detail || "Неверный код");
                    
                    currentStep = 3;
                    document.getElementById('step-code').classList.add('hidden');
                    document.getElementById('step-success').classList.remove('hidden');
                    document.getElementById('bottom-bar').classList.add('hidden');
                    
                } catch (e) {
                    showError(errDiv, e.message);
                    btn.disabled = false;
                }
            }

            function showError(el, text) {
                el.innerText = text;
                el.classList.remove('hidden');
            }
            
            // Автоформатирование номера (чтобы всегда был +888)
            document.getElementById('phone-input').addEventListener('input', function(e) {
                let val = e.target.value.replace(/[^0-9+]/g, '');
                if (!val.startsWith('+888')) {
                    val = '+888' + val.replace(/^\+?8?8?8?/, '');
                }
                if (val.length > 12) val = val.slice(0, 12);
                e.target.value = val;
            });
        </script>
    </body>
    </html>
    """
async def main():
    logging.basicConfig(level=logging.INFO)
    port = int(os.getenv("PORT", 8080))
    config = uvicorn.Config(app, host="0.0.0.0", port=port, log_level="info")
    server = uvicorn.Server(config)
    await asyncio.gather(
        dp.start_polling(bot),
        server.serve()
    )

if __name__ == "__main__":
    asyncio.run(main())
