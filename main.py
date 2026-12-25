import sqlite3
import time
import requests
import re
from datetime import datetime

# =====================================
# APEX SUPPORT BOT 2.0
# =====================================

SUPPORT_TOKEN = "9225400056:AAFvhY_RNF-xUnGavRRkTJhTgEcAxyD47kM"
ADMIN_ID = 1466471916
GROUP_ID = -1005663912319

API = f"https://api.telegram.org/bot{SUPPORT_TOKEN}/"

session = requests.Session()

db = sqlite3.connect("support.db", check_same_thread=False)
db.execute("PRAGMA journal_mode=WAL")

# =====================================
# DATABASE
# =====================================

db.execute("""
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    user_id INTEGER,
    username TEXT,
    tariff TEXT,
    subject TEXT,
    topic TEXT,
    deadline TEXT,
    details TEXT,
    status TEXT
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER,
    user_id INTEGER,
    sender TEXT,
    message TEXT,
    created_at TEXT
)
""")

db.commit()

admin_state = {}


# =====================================
# TELEGRAM API
# =====================================

def api(method, data=None):

    response = session.post(
        API + method,
        json=data or {},
        timeout=(15, 45)
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(result)

    return result["result"]


def send(chat_id, text, keyboard=None):

    data = {
        "chat_id": chat_id,
        "text": text
    }

    if keyboard:
        data["reply_markup"] = {
            "keyboard": keyboard,
            "resize_keyboard": True
        }

    return api("sendMessage", data)


# =====================================
# MESSAGE HISTORY
# =====================================

def save_message(order_id, user_id, sender, message):

    db.execute("""
        INSERT INTO messages
        (order_id, user_id, sender, message, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (
        order_id,
        user_id,
        sender,
        message,
        datetime.now().isoformat(timespec="seconds")
    ))

    db.commit()


# =====================================
# ORDERS
# =====================================

def get_order(order_id):

    return db.execute(
        "SELECT * FROM orders WHERE id = ?",
        (order_id,)
    ).fetchone()


def format_order(order_id):

    row = get_order(order_id)

    if not row:
        return None

    return (
        f"📋 ЗАЯВКА №{row[0]}\n"
        f"Статус: {row[8]}\n\n"
        f"Клиент: @{row[2] or 'нет'}\n"
        f"ID: {row[1]}\n"
        f"Тариф: {row[3]}\n"
        f"Предмет: {row[4]}\n"
        f"Тема: {row[5]}\n"
        f"Срок: {row[6]}\n"
        f"Пожелания: {row[7]}"
    )


def parse_order(text):

    try:

        lines = [
            line.strip()
            for line in text.splitlines()
            if line.strip()
        ]

        match = re.search(r"ЗАЯВКА\s*№\s*(\d+)", text)

        if not match:
            return None

        order_id = int(match.group(1))

        user_match = re.search(r"\[ID:\s*(\d+)\]", text)

        if not user_match:
            return None

        user_id = int(user_match.group(1))

        username_match = re.search(r"@([a-zA-Z0-9_]+)", text)

        username = username_match.group(1) if username_match else ""

        fields = {}

        for line in lines:

            if ":" in line:

                key, value = line.split(":", 1)

                fields[key.strip()] = value.strip()

        db.execute("""
            INSERT OR REPLACE INTO orders
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            order_id,
            user_id,
            username,
            fields.get("Тариф", "-"),
            fields.get("Предмет", "-"),
            fields.get("Тема", "-"),
            fields.get("Срок", "-"),
            fields.get("Пожелания", "-"),
            fields.get("Статус", "В работе")
        ))

        db.commit()

        return order_id

    except Exception as error:

        print("ORDER ERROR:", error, flush=True)

        return None


# =====================================
# CLIENT IDENTIFICATION
# =====================================

def extract_client_id(message):

    content = (
        message.get("text", "")
        or message.get("caption", "")
    )

    match = re.search(r"\[ID:\s*(\d+)\]", content)

    if match:
        return int(match.group(1))

    return None


def extract_order_id(message):

    content = (
        message.get("text", "")
        or message.get("caption", "")
    )

    match = re.search(r"\[ЗАЯВКА:\s*(\d+)\]", content)

    if match:
        return int(match.group(1))

    return None


# =====================================
# MEDIA TRANSFER
# =====================================

MEDIA_TYPES = {
    "photo": "sendPhoto",
    "document": "sendDocument",
    "voice": "sendVoice",
    "video": "sendVideo",
    "audio": "sendAudio",
    "animation": "sendAnimation",
    "video_note": "sendVideoNote",
    "sticker": "sendSticker"
}


def forward_media(target_id, message, prefix=""):

    for media_type, method in MEDIA_TYPES.items():

        if media_type not in message:
            continue

        item = message[media_type]

        if media_type == "photo":
            file_id = item[-1]["file_id"]

        elif media_type == "video_note":
            file_id = item["file_id"]

        elif media_type == "sticker":
            file_id = item["file_id"]

        else:
            file_id = item["file_id"]

        data = {
            "chat_id": target_id,
            media_type: file_id
        }

        caption = message.get("caption", "")

        if media_type not in ("sticker", "video_note"):
            if prefix or caption:
                data["caption"] = (prefix + caption)[:1024]

        api(method, data)

        return True

    return False


# =====================================
# ADMIN NOTIFICATIONS
# =====================================

def notify_admin(order_id, user_id, username, message):

    text = (
        f"📩 НОВОЕ СООБЩЕНИЕ\n\n"
        f"Заявка: №{order_id or 'не указана'}\n"
        f"Клиент: @{username or 'без ника'}\n"
        f"Сообщение:\n{message}\n\n"
        f"[ID:{user_id}]"
    )

    if order_id:
        text += f"\n[ЗАЯВКА:{order_id}]"

    send(ADMIN_ID, text)


# =====================================
# ADMIN ORDER MANAGEMENT
# =====================================

def show_admin_keyboard():

    return [
        ["✏️ Изменить заказ", "📋 Показать заказ"],
        ["💬 История переписки"]
    ]


def handle_admin(message):

    text = message.get("text", "").strip()

    # Получение заявки, пересланной менеджером

    if "ЗАЯВКА" in text and "[ID:" in text:

        order_id = parse_order(text)

        if order_id:

            admin_state[ADMIN_ID] = {
                "order_id": order_id
            }

            card = format_order(order_id)

            send(
                ADMIN_ID,
                f"✅ Заявка №{order_id} принята!\n\n"
                f"{card}\n"
                f"[ID:{get_order(order_id)[1]}]\n"
                f"[ЗАЯВКА:{order_id}]",
                show_admin_keyboard()
            )

        return

    state = admin_state.get(ADMIN_ID, {})

    order_id = state.get("order_id")

    if text == "📋 Показать заказ":

        if order_id:

            row = get_order(order_id)

            card = format_order(order_id)

            if row and card:
                send(
                    ADMIN_ID,
                    card + f"\n[ID:{row[1]}]\n[ЗАЯВКА:{order_id}]",
                    show_admin_keyboard()
                )

        else:

            send(ADMIN_ID, "Сначала выбери заявку.")

        return

    if text == "💬 История переписки":

        if not order_id:
            send(ADMIN_ID, "Нет выбранной заявки.")
            return

        rows = db.execute("""
            SELECT sender, message, created_at
            FROM messages
            WHERE order_id = ?
            ORDER BY id DESC
            LIMIT 30
        """, (order_id,)).fetchall()

        if not rows:
            send(ADMIN_ID, "История пока пустая.")
            return

        history = "💬 ИСТОРИЯ ПЕРЕПИСКИ\n\n"

        for sender, content, created in reversed(rows):

            history += (
                f"{created}\n"
                f"{sender}: {content[:500]}\n\n"
            )

        row = get_order(order_id)

        send(
            ADMIN_ID,
            history[:4000] +
            f"\n[ID:{row[1]}]\n[ЗАЯВКА:{order_id}]"
        )

        return

    if text == "✏️ Изменить заказ":

        if not order_id:
            send(ADMIN_ID, "Сначала выбери заявку.")
            return

        admin_state[ADMIN_ID]["step"] = "choose_field"

        send(
            ADMIN_ID,
            f"Что изменить в заявке №{order_id}?",
            [
                ["Тариф", "Предмет"],
                ["Тема", "Срок"],
                ["Пожелания", "Статус"],
                ["Отмена"]
            ]
        )

        return

    fields = {
        "Тариф": "tariff",
        "Предмет": "subject",
        "Тема": "topic",
        "Срок": "deadline",
        "Пожелания": "details",
        "Статус": "status"
    }

    if state.get("step") == "choose_field":

        if text == "Отмена":

            admin_state[ADMIN_ID] = {
                "order_id": order_id
            }

            send(ADMIN_ID, "Изменение отменено.", show_admin_keyboard())

            return

        if text in fields:

            admin_state[ADMIN_ID]["field"] = fields[text]
            admin_state[ADMIN_ID]["step"] = "enter_value"

            send(ADMIN_ID, f"Введи новое значение для поля «{text}».")

            return

    if state.get("step") == "enter_value":

        if text == "Отмена":

            admin_state[ADMIN_ID] = {
                "order_id": order_id
            }

            send(ADMIN_ID, "Изменение отменено.", show_admin_keyboard())

            return

        field = state["field"]

        db.execute(
            f"UPDATE orders SET {field} = ? WHERE id = ?",
            (text, order_id)
        )

        db.commit()

        row = get_order(order_id)

        admin_state[ADMIN_ID] = {
            "order_id": order_id
        }

        card = format_order(order_id)

        send(
            ADMIN_ID,
            f"✅ Заявка №{order_id} обновлена!\n\n"
            f"{card}\n"
            f"[ID:{row[1]}]\n"
            f"[ЗАЯВКА:{order_id}]",
            show_admin_keyboard()
        )

        send(
            row[1],
            f"ℹ️ Менеджер обновил вашу заявку №{order_id}:\n\n"
            f"{card}"
        )

        if GROUP_ID:

            try:
                send(
                    GROUP_ID,
                    f"🔄 ОБНОВЛЕНИЕ ЗАЯВКИ №{order_id}:\n\n{card}"
                )
            except Exception as error:
                print("GROUP ERROR:", error)

        return

    # Ответ менеджера через Reply

    reply = message.get("reply_to_message")

    if not reply:

        send(
            ADMIN_ID,
            "Чтобы ответить клиенту, используй Reply "
            "на его сообщении."
        )

        return

    target_id = extract_client_id(reply)

    if not target_id:

        send(
            ADMIN_ID,
            "Не удалось определить клиента. "
            "Ответь на уведомление с ID клиента."
        )

        return

    reply_order = extract_order_id(reply)

    if reply_order:

        order = get_order(reply_order)

        if not order or order[1] != target_id:

            send(ADMIN_ID, "Ошибка: заявка не принадлежит этому клиенту.")

            return

    content = text or message.get("caption", "[Медиафайл]")

    try:

        if forward_media(
            target_id,
            message,
            prefix="💬 Менеджер: "
        ):

            save_message(
                reply_order,
                target_id,
                "Менеджер",
                content
            )

        elif text and not text.startswith("/"):

            send(
                target_id,
                f"💬 Менеджер:\n{text}"
            )

            save_message(
                reply_order,
                target_id,
                "Менеджер",
                text
            )

        else:
            return

        send(ADMIN_ID, f"✅ Сообщение отправлено клиенту [ID:{target_id}]")

    except Exception as error:

        send(ADMIN_ID, f"❌ Ошибка отправки: {error}")


# =====================================
# CLIENT MESSAGES
# =====================================

def handle_client(message):

    chat_id = message["chat"]["id"]

    text = message.get("text", "").strip()

    username = message.get("from", {}).get("username", "")

    order_id = None

    if text.startswith("/start"):

        parts = text.split()

        if len(parts) == 2 and parts[1].startswith("order_"):

            value = parts[1][6:]

            if value.isdigit():

                order_id = int(value)

                order = get_order(order_id)

                if not order:

                    send(chat_id, "❌ Заявка не найдена.")

                    return

                if order[1] != chat_id:

                    send(chat_id, "❌ Эта заявка принадлежит другому клиенту.")

                    return

                send(
                    chat_id,
                    f"Здравствуйте! Чат по заявке №{order_id} открыт.\n"
                    f"Напишите ваше сообщение."
                )

                notify_admin(
                    order_id,
                    chat_id,
                    username,
                    "Клиент открыл чат поддержки."
                )

                return

        send(
            chat_id,
            "Здравствуйте! Это служба поддержки APEX.\n\n"
            "Напишите ваше сообщение, и менеджер ответит вам."
        )

        notify_admin(
            None,
            chat_id,
            username,
            text or "Клиент запустил бота."
        )

        return

    # Определяем заявку по базе данных

    orders = db.execute("""
        SELECT id FROM orders
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT 1
    """, (chat_id,)).fetchone()

    if orders:
        order_id = orders[0]

    content = text or message.get("caption", "[Медиафайл]")

    if forward_media(
        ADMIN_ID,
        message,
        prefix=(
            f"👤 @{username or 'Клиент'} "
            f"[ID:{chat_id}] "
            f"[ЗАЯВКА:{order_id}]\n"
        )
    ):

        save_message(
            order_id,
            chat_id,
            "Клиент",
            content
        )

        return

    if text:

        notify_admin(
            order_id,
            chat_id,
            username,
            text
        )

        save_message(
            order_id,
            chat_id,
            "Клиент",
            text
        )


# =====================================
# MAIN HANDLER
# =====================================

def handle_message(message):

    chat_id = message["chat"]["id"]

    # Администратор

    if chat_id == ADMIN_ID:

        handle_admin(message)

        return

    # Остальные групповые чаты игнорируем

    if chat_id < 0:
        return

    # Клиент

    handle_client(message)


# =====================================
# START
# =====================================

print("================================", flush=True)
print("       APEX SUPPORT BOT 2.0", flush=True)
print("================================", flush=True)

try:
    info = api("getMe")
    print("TELEGRAM CONNECTED:", info["username"], flush=True)

    updates = api("getUpdates", {"timeout": 1})
    print("TELEGRAM UPDATES:", len(updates), flush=True)

except Exception as error:
    print("TELEGRAM CONNECTION ERROR:", repr(error), flush=True)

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

                except Exception as error:

                    print(
                        "MESSAGE ERROR:",
                        error,
                        flush=True
                    )

    except Exception as error:

        print("BOT ERROR:", error, flush=True)

        time.sleep(5)
