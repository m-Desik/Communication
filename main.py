import sqlite3
import time
import requests

# === НАСТРОЙКИ ВТОРОГО БОТА ===
SUPPORT_TOKEN = "9225400056:AAFvhY_RNF-xUnGavRRkTJhTgEcAxyD47kM"
ADMIN_ID = 1466471916        # Твой Telegram ID
GROUP_ID = -1005663912319   # ID закрытой группы с заявками

API = "https://telegram.org" + SUPPORT_TOKEN + "/"

session = requests.Session()

db = sqlite3.connect("support.db", check_same_thread=False)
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
db.commit()

admin_state = {}
active_client_id = None

def api(method, data=None):
    r = session.post(API + method, json=data or {}, timeout=(15, 45))
    r.raise_for_status()
    res = r.json()
    if not res.get("ok"):
        raise RuntimeError(res)
    return res["result"]

def send(chat_id, text, keyboard=None):
    data = {"chat_id": chat_id, "text": text}
    if keyboard:
        data["reply_markup"] = {"keyboard": keyboard, "resize_keyboard": True}
    return api("sendMessage", data)

def parse_forwarded_order(text):
    try:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        order_id = int(lines[0].split("№")[1].strip())
        user_id = int(text.split("[ID:")[1].split("]")[0])
        username = ""
        if "@" in lines[1]:
            username = lines[1].split("@")[1].split()[0]

        data = {}
        for line in lines[2:]:
            if ":" in line:
                k, v = line.split(":", 1)
                data[k.strip()] = v.strip()

        db.execute("""
            INSERT OR REPLACE INTO orders (id, user_id, username, tariff, subject, topic, deadline, details, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            order_id,
            user_id,
            username,
            data.get("Тариф", "-"),
            data.get("Предмет", "-"),
            data.get("Тема", "-"),
            data.get("Срок", "-"),
            data.get("Пожелания", "-"),
            data.get("Статус", "В работе")
        ))
        db.commit()
        return order_id
    except Exception as e:
        print("Ошибка парсинга заявки:", e)
        return None

def format_order(order_id):
    row = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not row:
        return None, None
    text = (
        f"📋 ЗАЯВКА №{row[0]} [{row[8]}]\n"
        f"Клиент: @{row[2] or 'нет'} [ID:{row[1]}]\n"
        f"Тариф: {row[3]}\n"
        f"Предмет: {row[4]}\n"
        f"Тема: {row[5]}\n"
        f"Срок: {row[6]}\n"
        f"Пожелания: {row[7]}"
    )
    return text, row[1]

def forward_media_to_user(target_id, msg, prefix=""):
    caption = f"{prefix}{msg.get('caption', '')}".strip()
    if "photo" in msg:
        file_id = msg["photo"][-1]["file_id"]
        api("sendPhoto", {"chat_id": target_id, "photo": file_id, "caption": caption})
        return True
    if "document" in msg:
        file_id = msg["document"]["file_id"]
        api("sendDocument", {"chat_id": target_id, "document": file_id, "caption": caption})
        return True
    if "voice" in msg:
        file_id = msg["voice"]["file_id"]
        api("sendVoice", {"chat_id": target_id, "voice": file_id, "caption": caption})
        return True
    return False

def handle_message(msg):
    global active_client_id
    chat_id = msg["chat"]["id"]

    if chat_id < 0:
        return

    text = msg.get("text", "").strip()
    username = msg.get("from", {}).get("username", "")

    # ================= ЛОГИКА ДЛЯ АДМИНА =================
    if chat_id == ADMIN_ID:
        if "ЗАЯВКА №" in text and "[ID:" in text:
            oid = parse_forwarded_order(text)
            if oid:
                card, cid = format_order(oid)
                active_client_id = cid
                admin_state[ADMIN_ID] = {"order_id": oid}
                kb = [["✏️ Изменить заказ", "📋 Показать заказ"]]
                send(ADMIN_ID, f"✅ Заявка №{oid} принята в работу!\nТеперь можешь писать сюда — сообщения уйдут клиенту.\n\n{card}", kb)
                return

        if text == "📋 Показать заказ":
            if ADMIN_ID in admin_state and "order_id" in admin_state[ADMIN_ID]:
                card, _ = format_order(admin_state[ADMIN_ID]["order_id"])
                if card:
                    send(ADMIN_ID, card, [["✏️ Изменить заказ", "📋 Показать заказ"]])
            else:
                send(ADMIN_ID, "Нет активного заказа. Перешли заявку из группы или введи /order НОМЕР")
            return

        if text.startswith("/order"):
            parts = text.split()
            if len(parts) == 2 and parts[1].isdigit():
                oid = int(parts[1])
                card, cid = format_order(oid)
                if card:
                    active_client_id = cid
                    admin_state[ADMIN_ID] = {"order_id": oid}
                    send(ADMIN_ID, card, [["✏️ Изменить заказ", "📋 Показать заказ"]])
                else:
                    send(ADMIN_ID, "Заявка не найдена. Перешли её из группы.")
            return

        if text == "✏️ Изменить заказ":
            if ADMIN_ID not in admin_state or "order_id" not in admin_state[ADMIN_ID]:
                send(ADMIN_ID, "Сначала перешли заявку из группы.")
                return
            oid = admin_state[ADMIN_ID]["order_id"]
            kb = [
                ["Тариф", "Предмет"],
                ["Тема", "Срок"],
                ["Пожелания", "Статус"],
                ["Отмена"]
            ]
            admin_state[ADMIN_ID]["step"] = "choose_field"
            send(ADMIN_ID, f"Выбери, что изменить в заявке №{oid}:", kb)
            return

        fields = {
            "Тариф": "tariff",
            "Предмет": "subject",
            "Тема": "topic",
            "Срок": "deadline",
            "Пожелания": "details",
            "Статус": "status"
        }
        if ADMIN_ID in admin_state and admin_state[ADMIN_ID].get("step") == "choose_field":
            if text == "Отмена":
                admin_state[ADMIN_ID].pop("step", None)
                send(ADMIN_ID, "Редактирование отменено.", [["✏️ Изменить заказ", "📋 Показать заказ"]])
                return
            if text in fields:
                admin_state[ADMIN_ID]["field"] = fields[text]
                admin_state[ADMIN_ID]["step"] = "enter_value"
                send(ADMIN_ID, f"Введи новое значение для поля «{text}»:")
                return

        if ADMIN_ID in admin_state and admin_state[ADMIN_ID].get("step") == "enter_value":
            if text == "Отмена":
                admin_state[ADMIN_ID].pop("step", None)
                admin_state[ADMIN_ID].pop("field", None)
                send(ADMIN_ID, "Отменено.", [["✏️ Изменить заказ", "📋 Показать заказ"]])
                return

            oid = admin_state[ADMIN_ID]["order_id"]
            field = admin_state[ADMIN_ID]["field"]
            db.execute(f"UPDATE orders SET {field} = ? WHERE id = ?", (text, oid))
            db.commit()

            admin_state[ADMIN_ID] = {"order_id": oid}
            card, cid = format_order(oid)

            send(ADMIN_ID, f"✅ Заявка №{oid} обновлена!\n\n{card}", [["✏️ Изменить заказ", "📋 Показать заказ"]])
            if cid:
                send(cid, f"ℹ️ Менеджер обновил данные по вашей заявке №{oid}:\n\n{card}")
            if GROUP_ID:
                try:
                    send(GROUP_ID, f"🔄 ОБНОВЛЕНИЕ ЗАЯВКИ №{oid}:\n\n{card}")
                except Exception:
                    pass
            return

        target_id = None
        if "reply_to_message" in msg:
            rep_text = msg["reply_to_message"].get("text", "") or msg["reply_to_message"].get("caption", "")
            if "[ID:" in rep_text:
                try:
                    target_id = int(rep_text.split("[ID:")[1].split("]")[0])
                    active_client_id = target_id
                    row = db.execute("SELECT id FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT 1", (target_id,)).fetchone()
                    if row:
                        admin_state[ADMIN_ID] = {"order_id": row[0]}
                except Exception:
                    pass

        if not target_id:
            target_id = active_client_id

        if not target_id:
            send(ADMIN_ID, "Бот работает! Кому отправить сообщение? Перешли заявку из группы или ответь (Reply) на сообщение клиента.")
            return

        if forward_media_to_user(target_id, msg, prefix="💬 Менеджер: "):
            send(ADMIN_ID, f"✓ Файл отправлен клиенту [ID:{target_id}]")
            return

        if text and not text.startswith("/"):
            send(target_id, f"💬 Менеджер:\n{text}")
            send(ADMIN_ID, f"✓ Отправлено [ID:{target_id}]")
        return

    # ================= ЛОГИКА ДЛЯ КЛИЕНТА =================
    if text.startswith("/start"):
        parts = text.split()
        if len(parts) == 2 and parts[1].startswith("order_"):
            oid_str = parts[1].replace("order_", "")
            if oid_str.isdigit():
                oid = int(oid_str)
                active_client_id = chat_id
                card, _ = format_order(oid)
                if card:
                    admin_state[ADMIN_ID] = {"order_id": oid}
                    send(chat_id, f"Здравствуйте! Чат с менеджером по заявке №{oid} открыт.\nНапишите ваш вопрос или уточнение:")
                    send(ADMIN_ID, f"🔔 Клиент @{username or 'без_ника'} [ID:{chat_id}] открыл чат по заявке!\n\n{card}", [["✏️ Изменить заказ", "📋 Показать заказ"]])
                else:
                    send(chat_id, f"Здравствуйте! Чат по заявке №{oid} открыт. Напишите ваше сообщение, менеджер скоро ответит:")
                    send(ADMIN_ID, f"🔔 Клиент @{username or 'без_ника'} [ID:{chat_id}] перешёл по заявке №{oid}!\n(Перешли карточку заявки №{oid} из группы сюда, чтобы загрузить её в меню редактирования)")
