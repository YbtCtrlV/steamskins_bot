import os
import time
import re
import requests
import urllib.parse
import telebot  # pytelegrambotapi

# ---------- Настройки ----------
BOT_TOKEN = os.getenv("BOT_TOKEN")  # рекомендуется хранить токен в переменной окружения
if not BOT_TOKEN:
    # если захочешь, временно вставь токен прямо сюда (не публикуй)
    # BOT_TOKEN = "ВАШ_ТОКЕН_ЗДЕСЬ"
    raise SystemExit("Ошибка: не найден BOT_TOKEN в переменных окружения. Установи BOT_TOKEN и запусти снова.")

APPID = 730  # CS2 / CS:GO
USD_CURRENCY = 1  # запрос цены с торговой площадки в USD

# Варианты качеств и их английские синонимы в имени предмета
QUALITIES = {
    "Закалённое в боях": "Battle-Scarred",
    "Поношенное": "Well-Worn",
    "После полевых испытаний": "Field-Tested",
    "Немного поношенное": "Minimal Wear",
    "Прямо с завода": "Factory New"
}

# Кэш курса USD->KZT (чтобы не дергать API часто)
EXCHANGE_CACHE = {"rate": None, "ts": 0}
EXCHANGE_TTL = 300  # сек


# ---------- Утилиты ----------
def fetch_usd_to_kzt():
    """Возвращает курс USD -> KZT, кэширует на EXCHANGE_TTL секунд."""
    now = time.time()
    if EXCHANGE_CACHE["rate"] and (now - EXCHANGE_CACHE["ts"] < EXCHANGE_TTL):
        return EXCHANGE_CACHE["rate"]

    try:
        resp = requests.get("https://api.exchangerate.host/latest?base=USD&symbols=KZT", timeout=10)
        resp.raise_for_status()
        data = resp.json()
        rate = data["rates"].get("KZT")
        if rate:
            EXCHANGE_CACHE["rate"] = rate
            EXCHANGE_CACHE["ts"] = now
            return rate
    except Exception:
        return None
    return None


def parse_price_text(price_text):
    """
    Парсит строку вида '$4.57', 'US$4.57' или '4,57' и возвращает float в USD.
    Если парсинг не удался — возвращает None.
    """
    if not price_text:
        return None
    # Убираем нечисловые символы, кроме запятой и точки и минуса
    # Но оставим знак $ для определения валюты (в основном $ присутствует).
    # Попробуем найти число через регулярку
    m = re.search(r"([0-9]+[.,]?[0-9]*)", price_text.replace(" ", ""))
    if not m:
        return None
    num_str = m.group(1).replace(",", ".")
    try:
        return float(num_str)
    except ValueError:
        return None


def get_price_from_steam(market_hash_name):
    """
    Запрашивает official Steam priceoverview для указанного market_hash_name в USD.
    Возвращает словарь {'success': bool, 'lowest_price': str or None, 'median_price': str or None, 'volume': str or None}
    """
    encoded = urllib.parse.quote(market_hash_name, safe="")
    url = (
        f"https://steamcommunity.com/market/priceoverview/"
        f"?appid={APPID}&currency={USD_CURRENCY}&market_hash_name={encoded}"
    )
    try:
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception:
        return {"success": False}


def format_currency_usd(value):
    """Форматирование USD с 2 знаками"""
    return f"${value:,.2f}"


def format_currency_kzt(value):
    """Форматирование KZT как целое с разделителем тысяч"""
    return f"{int(round(value)):,} KZT"


# ---------- Бизнес-логика ----------
def build_price_report(base_name):
    """
    Для base_name (напр. 'USP-S | The Traitor') возвращает текст отчёта по всем качествам.
    """
    usd_to_kzt = fetch_usd_to_kzt()
    lines = []
    lines.append(f"Цены для: {base_name}\n(USD / KZT)\n")

    for ru_q, en_q in QUALITIES.items():
        full_name = f"{base_name} ({en_q})"
        data = get_price_from_steam(full_name)
        if not data.get("success"):
            lines.append(f"{ru_q}: ❌ нет данных")
            continue

        lowest = data.get("lowest_price")
        if not lowest:
            lines.append(f"{ru_q}: ❌ нет данных")
            continue

        usd_value = parse_price_text(lowest)
        # если не распарсили в число — просто выведем текст как есть
        if usd_value is None:
            lines.append(f"{ru_q}: {lowest} / —")
            continue

        if usd_to_kzt:
            kzt_value = usd_value * usd_to_kzt
            lines.append(f"{ru_q}: {format_currency_usd(usd_value)} / {format_currency_kzt(kzt_value)}")
        else:
            lines.append(f"{ru_q}: {format_currency_usd(usd_value)} / (KZT — курс недоступен)")

    return "\n".join(lines)


# ---------- Telegram Bot ----------
bot = telebot.TeleBot(BOT_TOKEN, parse_mode=None)


@bot.message_handler(commands=["start", "help"])
def send_welcome(message):
    text = (
        "Привет! Я бот, который показывает минимальные цены скинов CS:GO/CS2 по качествам.\n\n"
        "Отправь название скина в формате, например:\n"
        "USP-S | The Traitor\n\n"
        "Я верну минимальную цену для каждого качества (USD и KZT).\n"
        "Примеры команд: /start /help\n"
    )
    bot.send_message(message.chat.id, text)


@bot.message_handler(func=lambda m: True)
def handle_skin_query(message):
    user_text = message.text.strip()
    if not user_text:
        bot.send_message(message.chat.id, "Пожалуйста, отправь название скина, например: USP-S | The Traitor")
        return

    # отправляем индикатор ожидания (если чат поддерживает)
    try:
        bot.send_chat_action(message.chat.id, "typing")
    except Exception:
        pass

    report = build_price_report(user_text)
    # Если слишком длинный, можно разбить на несколько сообщений
    # Но обычно отчёт небольшой — отправляем одним сообщением
    bot.send_message(message.chat.id, report)


if __name__ == "__main__":
    print("Бот запущен. Ожидаю сообщений...")
    # Большинство используют long polling
    bot.infinity_polling(timeout=30, long_polling_timeout=60)
