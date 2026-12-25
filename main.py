import sqlite3
import time
import requests
import hmac
import hashlib
import re

# =====================================
# APEX SUPPORT 2.0
# =====================================

SUPPORT_TOKEN = "9225400056:AAFvhY_RNF-xUnGavRRkTJhTgEcAxyD47kM"
ADMIN_ID = 1466471916

# ТОТ ЖЕ СЕКРЕТ, ЧТО И В ПЕРВОМ БОТЕ
SHARED_SECRET = "158369"

API = f"https://api.telegram.org/bot{SUPPORT_TOKEN.strip()}/"

session = requests.Session()

db = sqlite3.connect("support.db", timeout=30)
db.execute("PRAGMA journal_mode=WAL")

db.execute("""
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    username TEXT,
    order_number TEXT,
    status TEXT DEFAULT 'Открыт'
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER,
    sender TEXT,
    message TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
)
""")

db.commit()


# =====================================
# TELEGRAM API
# =====================================

def api(method, data=None):
    r = session.post(API + method, json=data or {}, timeout=(15, 45))
    r.raise_for_status()

    result = r.json()

    if not result.get("ok"):
        raise RuntimeError(result)

    return result["result"]


def send(chat_id, text, keyboard=None):
    data = {"chat_id": chat_id, "text": text}

    if keyboard:
        data["reply_markup"] = {
            "keyboard": keyboard,
            "resize_keyboard": True
        }

    return api("sendMessage", data)


# =====================================
# ORDER SIGNATURE CHECK
# =====================================

def verify_order_payload(payload):
    match = re.fullmatch(
        r"o_(APEX-\d{6})_(\d+)_([a-f0-9]{16})",
        payload
    )

    if not match:
        return None

    order_number, user_id, signature = match.groups()

    raw = f"order|{order_number}|{user_id}"

    expected = hmac.new(
        SHARED_SECRET.encode(),
        raw.encode(),
        hashlib.sha256
    ).hexdigest()[:16]

    if not hmac.compare_digest(signature, expected):
        return None

    return order_number, int(user_id)


# =====================================
# TICKETS
# =====================================

def get_ticket(user_id):
    return db.execute("""
        SELECT * FROM tickets
        WHERE user_id=? AND status='Открыт'
        ORDER BY id DESC LIMIT 1
    """, (user_id,)).fetchone()


def create_ticket(user_id, username, order_number=None):
    cursor = db.execute("""
        INSERT INTO tickets (user_id, username, order_number)
        VALUES (?, ?, ?)
    """, (user_id, username, order_number))

    db.commit()

    return cursor.lastrowid


def save_message(ticket_id, sender, message):
    db.execute("""
        INSERT INTO messages (ticket_id, sender, message)
        VALUES (?, ?, ?)
    """, (ticket_id, sender, message))

    db.commit()


# =====================================
# MESSAGE TAGS
# =====================================

def ticket_header(ticket):
    return (
        f"💬 ОБРАЩЕНИЕ №{ticket[0]}\n"
        f"Клиент: @{ticket[2] or 'без ника'}\n"
        f"[ID:{ticket[1]}]\n"
        f"[ОБРАЩЕНИЕ:{ticket[0]}]\n"
        f"[ЗАКАЗ:{ticket[3] or 'НЕТ'}]"
    )


def extract_client(message):
    content = message.get("text", "") or message.get("caption", "")

    match = re.search(r"\[ID:(\d+)\]", content)

    if not match:
        return None

    return int(match.group(1))


def extract_ticket_id(message):
    content = message.get("text", "") or message.get("caption", "")

    match = re.search(r"\[ОБРАЩЕНИЕ:(\d+)\]", content)

    return int(match.group(1)) if match else None


# =====================================
# MEDIA
# =====================================

MEDIA = {
    "photo": "sendPhoto",
    "document": "sendDocument",
    "voice": "sendVoice",
    "video": "sendVideo",
    "audio": "sendAudio",
    "animation": "sendAnimation"
}


def forward_media(target, msg, prefix=""):
    for media_type, method in MEDIA.items():
        if media_type not in msg:
            continue

        item = msg[media_type]

        file_id = item[-1]["file_id"] if media_type == "photo" else item["file_id"]

        caption = (prefix + msg.get("caption", ""))[:1024]

        data = {
            "chat_id": target,
            media_type: file_id
        }

        if caption:
            data["caption"] = caption

        api(method, data)
        return True

    return False


# =====================================
# CLIENT START
# =====================================

def start_client(message):
    user_id = message["chat"]["id"]
    username = message.get("from", {}).get("username", "")

    text = message.get("text", "")
    parts = text.split(maxsplit=1)

    order_number = None

    if len(parts) == 2:
        result = verify_order_payload(parts[1])

        if not result:
            send(user_id, "❌ Ссылка недействительна.")
            return

        order_number, owner_id = result

        if owner_id != user_id:
            send(user_id, "❌ Эта ссылка предназначена другому клиенту.")
            return

    ticket = get_ticket(user_id)

    if ticket:
        if order_number and ticket[3] != order_number:
            ticket_id = create_ticket(user_id, username, order_number)
        else:
            ticket_id = ticket[0]
    else:
        ticket_id = create_ticket(user_id, username, order_number)

    ticket = db.execute(
        "SELECT * FROM tickets WHERE id=?",
        (ticket_id,)
    ).fetchone()

    send(
        user_id,
        f"Здравствуйте! Чат APEX SUPPORT открыт.\n"
        f"Номер обращения: {ticket_id}\n"
        f"Заказ: {order_number or 'Общий вопрос'}\n\n"
        "Напишите сообщение менеджеру.\n"
        "Чтобы закрыть обращение, нажмите кнопку.",
        [["Закрыть обращение"]]
    )

    send(
        ADMIN_ID,
        "🔔 НОВЫЙ ЧАТ APEX\n\n"
        + ticket_header(ticket)
        + "\n\nЧтобы ответить, используй Reply."
    )


# =====================================
# CLIENT MESSAGE
# =====================================

def handle_client(msg):
    user_id = msg["chat"]["id"]

    text = msg.get("text", "").strip()

    if text == "Закрыть обращение":
        ticket = get_ticket(user_id)

        if not ticket:
            send(user_id, "Открытого обращения нет.")
            return

        db.execute(
            "UPDATE tickets SET status='Закрыт' WHERE id=?",
            (ticket[0],)
        )
        db.commit()

        send(user_id, "Обращение закрыто. Спасибо!")
        send(ADMIN_ID, f"Обращение №{ticket[0]} закрыто клиентом.")
        return

    ticket = get_ticket(user_id)

    if not ticket:
        send(user_id, "Открой чат командой /start.")
        return

    content = text or msg.get("caption", "[Медиафайл]")

    if forward_media(
        ADMIN_ID,
        msg,
        prefix=ticket_header(ticket) + "\n\n👤 Клиент: "
    ):
        save_message(ticket[0], "Клиент", content)
        return

    if text:
        send(
            ADMIN_ID,
            ticket_header(ticket) + "\n\n"
            f"👤 Сообщение клиента:\n{text}\n\n"
            "Ответь через Reply."
        )

        save_message(ticket[0], "Клиент", text)


# =====================================
# ADMIN REPLY
# =====================================

def handle_admin(msg):
    text = msg.get("text", "").strip()

    if text.startswith("/close "):
        parts = text.split()

        if len(parts) != 2 or not parts[1].isdigit():
            send(ADMIN_ID, "Формат: /close НОМЕР")
            return

        ticket_id = int(parts[1])

        ticket = db.execute(
            "SELECT * FROM tickets WHERE id=? AND status='Открыт'",
            (ticket_id,)
        ).fetchone()

        if not ticket:
            send(ADMIN_ID, "Обращение не найдено.")
            return

        db.execute(
            "UPDATE tickets SET status='Закрыт' WHERE id=?",
            (ticket_id,)
        )
        db.commit()

        send(ticket[1], f"Менеджер закрыл обращение №{ticket_id}.")
        send(ADMIN_ID, f"Обращение №{ticket_id} закрыто.")
        return

    reply = msg.get("reply_to_message")

    if not reply:
        send(
            ADMIN_ID,
            "Для ответа клиенту используй Reply на его сообщении."
        )
        return

    user_id = extract_client(reply)
    ticket_id = extract_ticket_id(reply)

    if not user_id or not ticket_id:
        send(ADMIN_ID, "Не удалось определить клиента. Ответь на уведомление поддержки.")
        return

    ticket = db.execute(
        "SELECT * FROM tickets WHERE id=? AND user_id=? AND status='Открыт'",
        (ticket_id, user_id)
    ).fetchone()

    if not ticket:
        send(ADMIN_ID, "Обращение закрыто или не найдено.")
        return

    content = text or msg.get("caption", "[Медиафайл]")

    try:
        if forward_media(user_id, msg, "💬 Менеджер: "):
            save_message(ticket_id, "Менеджер", content)

        elif text and not text.startswith("/"):
            send(user_id, "💬 Менеджер:\n" + text)
            save_message(ticket_id, "Менеджер", text)

        else:
            return

        send(ADMIN_ID, f"✅ Отправлено клиенту. Обращение №{ticket_id}")

    except Exception as e:
        send(ADMIN_ID, f"❌ Ошибка: {e}")


# =====================================
# MAIN HANDLER
# =====================================

def handle_message(msg):
    chat_id = msg["chat"]["id"]

    text = msg.get("text", "").strip()

    if chat_id == ADMIN_ID:
        handle_admin(msg)
        return

    if chat_id < 0:
        return

    if text.startswith("/start"):
        start_client(msg)
        return

    handle_client(msg)


# =====================================
# START
# =====================================

print("APEX SUPPORT STARTED", flush=True)

offset = 0

while True:
    try:
        updates = api(
            "getUpdates",
            {
                "offset": offset,
                "timeout": 25,
                "allowed_updates": ["message"]
            }
        )

        for update in updates:
            offset = update["update_id"] + 1

            if "message" in update:
                try:
                    handle_message(update["message"])
                except Exception as e:
                    print("MESSAGE ERROR:", repr(e), flush=True)

    except Exception as e:
        print("BOT ERROR:", repr(e), flush=True)
        time.sleep(5)
