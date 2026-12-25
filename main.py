
import sqlite3
import requests
import time
import os

print("=== APEX ANDREY ===")

# =========================
# НАСТРОЙКИ
# =========================

TOKEN = os.getenv("9225400056:AAFvhY_RNF-xUnGavRRkTJhTgEcAxyD47kM")
ADMIN_ID = int(os.getenv("1466471916")

API = f"https://api.telegram.org/bot{TOKEN}/"

db = sqlite3.connect("andrey.db", check_same_thread=False)
db.row_factory = sqlite3.Row

# =========================
# БАЗА ДАННЫХ
# =========================

db.execute("""
CREATE TABLE IF NOT EXISTS clients (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    order_number TEXT,
    active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    sender TEXT,
    message TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
""")

db.commit()

# =========================
# TELEGRAM API
# =========================

def api(method, data=None):
    try:
        response = requests.post(
            API + method,
            json=data or {},
            timeout=40
        )
        return response.json()
    except Exception as e:
        print("API ERROR:", e)
        return {}

def send(chat_id, text, keyboard=None):
    data = {
        "chat_id": chat_id,
        "text": text
    }

    if keyboard:
        data["reply_markup"] = keyboard

    return api("sendMessage", data)

def menu(chat_id):
    keyboard = {
        "keyboard": [
            [{"text": "📋 Мой заказ"}],
            [{"text": "💬 Написать менеджеру"}],
            [{"text": "❓ Помощь"}]
        ],
        "resize_keyboard": True
    }

    send(
        chat_id,
        "Добро пожаловать в APEX PROJECT!\n\n"
        "Здесь вы можете следить за своим заказом "
        "и общаться с менеджером.",
        keyboard
    )

# =========================
# РАБОТА С КЛИЕНТАМИ
# =========================

def get_client(user_id):
    return db.execute(
        "SELECT * FROM clients WHERE user_id=?",
        (user_id,)
    ).fetchone()

def save_client(user_id, username, first_name):
    db.execute("""
    INSERT INTO clients (user_id, username, first_name)
    VALUES (?, ?, ?)
    ON CONFLICT(user_id) DO UPDATE SET
        username=excluded.username,
        first_name=excluded.first_name
    """, (user_id, username, first_name))

    db.commit()

def save_message(user_id, sender, message):
    db.execute("""
    INSERT INTO messages (user_id, sender, message)
    VALUES (?, ?, ?)
    """, (user_id, sender, message))

    db.commit()

# =========================
# КЛИЕНТ
# =========================

def start(chat_id, user):
    save_client(
        chat_id,
        user.get("username"),
        user.get("first_name", "")
    )

    menu(chat_id)

def client_order(chat_id):
    client = get_client(chat_id)

    if not client or not client["order_number"]:
        send(chat_id, "Заказ пока не привязан к вашему аккаунту.")
        return

    send(
        chat_id,
        f"📋 Ваш заказ\n\n"
        f"Номер: {client['order_number']}"
    )

def client_message(chat_id, text):
    client = get_client(chat_id)

    if not client:
        return

    if not client["active"]:
        send(chat_id, "Общение по этому заказу временно приостановлено.")
        return

    save_message(chat_id, "client", text)

    username = (
        "@" + client["username"]
        if client["username"]
        else "Без username"
    )

    send(
        ADMIN_ID,
        f"💬 НОВОЕ СООБЩЕНИЕ\n\n"
        f"Клиент: {client['first_name']}\n"
        f"Username: {username}\n"
        f"ID: {chat_id}\n"
        f"Заказ: {client['order_number'] or 'Не привязан'}\n\n"
        f"Сообщение:\n{text}\n\n"
        f"Ответить:\n/reply {chat_id} ваш текст"
    )

    send(chat_id, "✅ Сообщение отправлено менеджеру.")

# =========================
# АДМИНИСТРАТОР
# =========================

def admin_command(chat_id, text):
    parts = text.split(maxsplit=2)
    command = parts[0]

    if command == "/clients":
        clients = db.execute(
            "SELECT * FROM clients ORDER BY created_at DESC"
        ).fetchall()

        if not clients:
            send(chat_id, "Клиентов пока нет.")
            return

        result = "👥 КЛИЕНТЫ APEX\n\n"

        for c in clients:
            result += (
                f"ID: {c['user_id']}\n"
                f"Имя: {c['first_name']}\n"
                f"Заказ: {c['order_number'] or 'Нет'}\n"
                f"Статус: {'Активен' if c['active'] else 'Отключён'}\n"
                f"Команда: /history {c['user_id']}\n\n"
            )

        send(chat_id, result[:4000])

    elif command == "/reply":
        if len(parts) < 3:
            send(chat_id, "Формат: /reply ID сообщение")
            return

        try:
            user_id = int(parts[1])
        except ValueError:
            send(chat_id, "Неверный ID клиента.")
            return

        message = parts[2]

        if not get_client(user_id):
            send(chat_id, "Клиент не найден.")
            return

        result = send(user_id, message)

        if result.get("ok"):
            save_message(user_id, "admin", message)
            send(chat_id, "✅ Ответ отправлен.")
        else:
            send(chat_id, "❌ Не удалось отправить сообщение.")

    elif command == "/history":
        if len(parts) < 2:
            send(chat_id, "Формат: /history ID")
            return

        try:
            user_id = int(parts[1])
        except ValueError:
            send(chat_id, "Неверный ID.")
            return

        messages = db.execute("""
        SELECT * FROM messages
        WHERE user_id=?
        ORDER BY id DESC LIMIT 20
        """, (user_id,)).fetchall()

        if not messages:
            send(chat_id, "История пуста.")
            return

        result = f"💬 ИСТОРИЯ КЛИЕНТА {user_id}\n\n"

        for m in reversed(messages):
            sender = "Клиент" if m["sender"] == "client" else "Ты"
            result += f"{sender}: {m['message']}\n\n"

        send(chat_id, result[:4000])

    elif command == "/bind":
        if len(parts) < 3:
            send(chat_id, "Формат: /bind ID НОМЕР_ЗАКАЗА")
            return

        try:
            user_id = int(parts[1])
        except ValueError:
            send(chat_id, "Неверный ID.")
            return

        order_number = parts[2].upper()

        db.execute(
            "UPDATE clients SET order_number=? WHERE user_id=?",
            (order_number, user_id)
        )
        db.commit()

        send(chat_id, "✅ Номер заказа привязан.")

    elif command == "/pause":
        if len(parts) < 2:
            send(chat_id, "Формат: /pause ID")
            return

        user_id = int(parts[1])

        db.execute(
            "UPDATE clients SET active=0 WHERE user_id=?",
            (user_id,)
        )
        db.commit()

        send(chat_id, "Общение приостановлено.")

    elif command == "/resume":
        if len(parts) < 2:
            send(chat_id, "Формат: /resume ID")
            return

        user_id = int(parts[1])

        db.execute(
            "UPDATE clients SET active=1 WHERE user_id=?",
            (user_id,)
        )
        db.commit()

        send(chat_id, "Общение возобновлено.")

    elif command == "/help":
        send(
            chat_id,
            "🛠 APEX ANDREY — КОМАНДЫ\n\n"
            "/clients — список клиентов\n"
            "/reply ID текст — ответить\n"
            "/history ID — история переписки\n"
            "/bind ID APEX-123456 — привязать заказ\n"
            "/pause ID — отключить общение\n"
            "/resume ID — включить общение\n"
            "/help — помощь"
        )

# =========================
# ОБРАБОТКА СООБЩЕНИЙ
# =========================

def handle(update):
    message = update.get("message")

    if not message:
        return

    chat_id = message["chat"]["id"]
    user = message.get("from", {})
    text = message.get("text", "").strip()

    if not text:
        return

    if chat_id == ADMIN_ID:
        if text.startswith("/"):
            admin_command(chat_id, text)
        else:
            send(chat_id, "Используй /reply ID сообщение.")
        return

    if text == "/start":
        start(chat_id, user)
        return

    if not get_client(chat_id):
        save_client(
            chat_id,
            user.get("username"),
            user.get("first_name", "")
        )

    if text == "📋 Мой заказ":
        client_order(chat_id)
        return

    if text == "💬 Написать менеджеру":
        send(chat_id, "Напишите ваше сообщение. Менеджер получит его.")
        return

    if text == "❓ Помощь":
        send(chat_id, "Напишите сообщение, и менеджер вам ответит.")
        return

    client_message(chat_id, text)

# =========================
# ЗАПУСК
# =========================

def main():
    print("APEX ANDREY запущен.")

    offset = None

    while True:
        try:
            data = {"timeout": 30}

            if offset is not None:
                data["offset"] = offset

            result = api("getUpdates", data)

            for update in result.get("result", []):
                offset = update["update_id"] + 1

                try:
                    handle(update)
                except Exception as e:
                    print("HANDLE ERROR:", e)

        except Exception as e:
            print("MAIN ERROR:", e)
            time.sleep(3)

if __name__ == "__main__":
    main()
