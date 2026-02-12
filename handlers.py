# Дополнительные обработчики для bot.py
# Этот файл содержит функции для записи сообщений и верификации

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from database import Database

db = Database()

def normalize_city(city: str) -> str:
    """Нормализация названия города для сравнения"""
    return city.lower().strip()

def format_time(minutes: int) -> str:
    """Форматирование времени для отображения"""
    if minutes < 60:
        return f"{minutes} мин."
    elif minutes < 1440:
        hours = minutes // 60
        return f"{hours} ч."
    elif minutes < 10080:
        days = minutes // 1440
        return f"{days} дн."
    elif minutes < 43200:
        weeks = minutes // 10080
        return f"{weeks} нед."
    elif minutes < 525600:
        months = minutes // 43200
        return f"{months} мес."
    else:
        years = minutes // 525600
        return f"{years} г."

async def record_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик записи сообщения"""
    message = update.message
    
    if message.text:
        context.user_data['message_type'] = 'text'
        context.user_data['message_content'] = message.text
    elif message.voice:
        context.user_data['message_type'] = 'voice'
        context.user_data['file_id'] = message.voice.file_id
    elif message.video_note:
        context.user_data['message_type'] = 'video_note'
        context.user_data['file_id'] = message.video_note.file_id
    elif message.video:
        context.user_data['message_type'] = 'video'
        context.user_data['file_id'] = message.video.file_id
    elif message.photo:
        context.user_data['message_type'] = 'photo'
        context.user_data['file_id'] = message.photo[-1].file_id
        context.user_data['message_content'] = message.caption
    elif message.document:
        context.user_data['message_type'] = 'document'
        context.user_data['file_id'] = message.document.file_id
        context.user_data['message_content'] = message.caption
    else:
        await message.reply_text("❌ Неподдерживаемый тип сообщения. Попробуйте снова.")
        return 2  # RECORDING_MESSAGE
    
    keyboard = [
        [InlineKeyboardButton("5 минут", callback_data="time_5m")],
        [InlineKeyboardButton("1 час", callback_data="time_1h")],
        [InlineKeyboardButton("1 день", callback_data="time_1d")],
        [InlineKeyboardButton("3 дня", callback_data="time_3d")],
        [InlineKeyboardButton("1 неделя", callback_data="time_1w")],
        [InlineKeyboardButton("1 месяц", callback_data="time_1mo")],
        [InlineKeyboardButton("1 год", callback_data="time_1y")],
        [InlineKeyboardButton("Свой период", callback_data="time_custom")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await message.reply_text(
        "✅ Сообщение записано!\n\n"
        "⏱ Шаг 3: Выбор периода неактивности\n\n"
        "Выберите, через какое время неактивности отправить сообщение:",
        reply_markup=reply_markup
    )
    
    return 3  # SELECTING_TIME
