import os
import logging
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, ConversationHandler, filters
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from database import Database
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Состояния разговора
(SELECTING_RECIPIENTS, RECORDING_MESSAGE, SELECTING_TIME, 
 SETTING_CITY, VERIFYING_CITY, CHOOSING_MESSAGE_MODE, 
 RECORDING_INDIVIDUAL_MESSAGES, AWAITING_VERIFICATION) = range(8)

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

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /start"""
    user = update.effective_user
    db.update_user(user_id=user.id, username=user.username, 
                   first_name=user.first_name, last_name=user.last_name)
    
    # Проверка реферальной ссылки
    if context.args and context.args[0].startswith('ref_'):
        referrer_id = int(context.args[0].split('_')[1])
        try:
            await context.bot.send_message(
                chat_id=referrer_id,
                text=f"✅ @{user.username or user.first_name} зарегистрировался в боте!"
            )
        except:
            pass
    
    keyboard = [
        [InlineKeyboardButton("📝 Создать сообщение", callback_data="create_message")],
        [InlineKeyboardButton("📬 Полученные", callback_data="received_messages")],
        [InlineKeyboardButton("📤 Мои сообщения", callback_data="my_messages")],
        [InlineKeyboardButton("ℹ️ Помощь", callback_data="help")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        f"Привет, {user.first_name}! 👋\n\n"
        f"Выберите действие:",
        reply_markup=reply_markup
    )
    return ConversationHandler.END

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик нажатий на кнопки"""
    query = update.callback_query
    await query.answer()
    
    # Обработка кнопки "Прочесть"
    if query.data.startswith("read_msg_"):
        parts = query.data.split("_")
        message_id = int(parts[2])
        recipient_id = int(parts[3])
        
        # Получаем информацию о сообщении
        message_data = db.get_message_by_id(message_id)
        
        if not message_data:
            await query.edit_message_text("❌ Сообщение не найдено.")
            return ConversationHandler.END
        
        sender_name = f"{message_data['sender_first_name']} {message_data.get('sender_last_name', '')}".strip()
        
        await query.edit_message_text(
            f"📬 Сообщение от {sender_name}\n\n"
            f"Для подтверждения знакомства, укажите город, откуда родом отправитель.\n\n"
            f"Введите название города:"
        )
        
        # Сохраняем контекст для верификации
        context.user_data['verifying_message_id'] = message_id
        context.user_data['verifying_recipient_id'] = recipient_id
        context.user_data['city_verification'] = message_data['city_verification']
        
        return AWAITING_VERIFICATION
    
    # Обработка кнопки "Отменить"
    elif query.data.startswith("cancel_msg_"):
        parts = query.data.split("_")
        message_id = int(parts[2])
        recipient_id = int(parts[3])
        
        db.cancel_message_for_recipient(recipient_id, message_id)
        
        await query.edit_message_text(
            "✅ Вы отказались от просмотра сообщения.\n\n"
            "Используйте /start для работы с ботом."
        )
        return ConversationHandler.END
    
    # Обработка кнопки "Создать сообщение"
    elif query.data == "create_message":
        await query.edit_message_text(
            "📋 Шаг 1: Выбор получателей\n\n"
            "Введите username получателей (через запятую или с новой строки).\n"
            "Можно с @ или без.\n\n"
            "Примеры:\n"
            "• @username1, @username2\n"
            "• username1\n"
            "  username2\n\n"
            "Когда закончите, отправьте /done"
        )
        context.user_data['recipients'] = []
        context.user_data['unregistered_users'] = []
        return SELECTING_RECIPIENTS
    
    # Обработка кнопки "Полученные сообщения"
    elif query.data == "received_messages":
        user_id = query.from_user.id
        messages = db.get_received_messages(user_id)
        
        if not messages:
            await query.edit_message_text(
                "📬 У вас пока нет полученных сообщений.\n\n"
                "Используйте /start для возврата в меню."
            )
            return ConversationHandler.END
        
        # Группируем сообщения
        pending = [m for m in messages if not m['is_delivered'] and not m['is_cancelled']]
        delivered = [m for m in messages if m['is_delivered']]
        cancelled = [m for m in messages if m['is_cancelled']]
        
        text = "📬 Полученные сообщения:\n\n"
        
        if pending:
            text += "⏳ Ожидают прочтения:\n"
            for msg in pending:
                sender = f"{msg['sender_first_name']} {msg.get('sender_last_name', '')}".strip()
                text += f"• От {sender} (@{msg.get('sender_username', 'нет username')})\n"
            text += "\n"
        
        if delivered:
            text += f"✅ Прочитано ({len(delivered)}):\n"
            for msg in delivered[:5]:  # Показываем только последние 5
                sender = f"{msg['sender_first_name']} {msg.get('sender_last_name', '')}".strip()
                text += f"• От {sender}\n"
            if len(delivered) > 5:
                text += f"  ... и ещё {len(delivered) - 5}\n"
            text += "\n"
        
        if cancelled:
            text += f"❌ Отменено ({len(cancelled)})\n\n"
        
        text += "Используйте /start для возврата в меню."
        
        await query.edit_message_text(text)
        return ConversationHandler.END
    
    # Обработка кнопки "Мои сообщения"
    elif query.data == "my_messages":
        user_id = query.from_user.id
        messages = db.get_messages_by_sender(user_id)
        
        if not messages:
            await query.edit_message_text(
                "📤 У вас пока нет созданных сообщений.\n\n"
                "Используйте /start для создания первого сообщения."
            )
            return ConversationHandler.END
        
        text = f"📤 Мои сообщения ({len(messages)}):\n\n"
        
        for i, msg in enumerate(messages[:10], 1):  # Показываем только первые 10
            status = "✅ Отправлено" if msg['is_sent'] else "⏳ Ожидает"
            delivered = msg.get('delivered_count', 0)
            total = msg.get('total_recipients', 0)
            
            text += f"{i}. {status}\n"
            text += f"   Получателей: {total}, доставлено: {delivered}\n"
            text += f"   Период: {format_time(msg['inactive_period'])}\n\n"
        
        if len(messages) > 10:
            text += f"... и ещё {len(messages) - 10} сообщений\n\n"
        
        text += "Используйте /start для возврата в меню."
        
        await query.edit_message_text(text)
        return ConversationHandler.END
    
    # Обработка кнопки "Помощь"
    elif query.data == "help":
        await query.edit_message_text(
            "ℹ️ Как пользоваться ботом:\n\n"
            "1️⃣ Выберите получателей (введите их username)\n"
            "2️⃣ Запишите сообщение (текст, голосовое, видео и т.д.)\n"
            "3️⃣ Укажите период неактивности (от 5 минут до 5 лет)\n"
            "4️⃣ Укажите город для верификации получателей\n\n"
            "Если вы не появитесь онлайн в течение указанного времени, "
            "бот отправит ваше сообщение выбранным контактам.\n\n"
            "Используйте /start для начала работы."
        )
        return ConversationHandler.END
    
    # Обработка выбора режима сообщений
    elif query.data == "msg_mode_single":
        await query.edit_message_text(
            "📝 Шаг 2: Запись сообщения\n\n"
            "Отправьте ОДНО сообщение, которое получат ВСЕ выбранные получатели.\n\n"
            "Это может быть:\n"
            "• Текст\n"
            "• Голосовое сообщение\n"
            "• Видеосообщение (кружок)\n"
            "• Видео\n"
            "• Фото\n"
            "• Документ"
        )
        context.user_data['message_mode'] = 'single'
        return RECORDING_MESSAGE
    
    elif query.data == "msg_mode_multiple":
        await query.edit_message_text(
            "📝 Шаг 2: Запись сообщений\n\n"
            "Вы выбрали режим \"Разные сообщения каждому\".\n\n"
            "Сейчас вы будете записывать сообщение для каждого получателя отдельно."
        )
        context.user_data['message_mode'] = 'multiple'
        context.user_data['current_recipient_index'] = 0
        context.user_data['individual_messages'] = []
        
        # Показываем первого получателя
        recipient = context.user_data['recipients'][0]
        await query.message.reply_text(
            f"📝 Сообщение для: {recipient['first_name']} {recipient.get('last_name', '')} (@{recipient['username']})\n\n"
            f"Отправьте сообщение для этого получателя:"
        )
        return RECORDING_INDIVIDUAL_MESSAGES
    
    # Обработка выбора времени
    elif query.data.startswith("time_"):
        return await select_time(update, context)
    
    return ConversationHandler.END

async def select_recipients(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик выбора получателей"""
    if update.message.text == "/done":
        if not context.user_data.get('recipients'):
            await update.message.reply_text(
                "❌ Вы не выбрали ни одного получателя. Введите username."
            )
            return SELECTING_RECIPIENTS
        
        # Проверка незарегистрированных пользователей
        unregistered = context.user_data.get('unregistered_users', [])
        
        if unregistered:
            bot_username = (await update.get_bot()).username
            unregistered_list = "\n".join([f"• @{u}" for u in unregistered])
            
            # Генерация реферальной ссылки
            sender_id = update.effective_user.id
            ref_link = f"https://t.me/{bot_username}?start=ref_{sender_id}"
            
            await update.message.reply_text(
                f"⚠️ Следующие пользователи не зарегистрированы в боте:\n\n"
                f"{unregistered_list}\n\n"
                f"📤 Отправьте им эту ссылку:\n"
                f"{ref_link}\n\n"
                f"Продолжить с зарегистрированными получателями? /continue или /cancel"
            )
            return SELECTING_RECIPIENTS
        
        recipients_list = "\n".join([
            f"• {r.get('first_name', '')} {r.get('last_name', '')} (@{r.get('username', 'без username')})"
            for r in context.user_data['recipients']
        ])
        
        # Если получателей больше одного, спрашиваем о режиме сообщений
        if len(context.user_data['recipients']) > 1:
            keyboard = [
                [InlineKeyboardButton("📝 Одно сообщение для всех", callback_data="msg_mode_single")],
                [InlineKeyboardButton("📝 Разные сообщения каждому", callback_data="msg_mode_multiple")]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)
            
            await update.message.reply_text(
                f"✅ Выбрано получателей: {len(context.user_data['recipients'])}\n\n"
                f"{recipients_list}\n\n"
                f"Выберите режим отправки:",
                reply_markup=reply_markup
            )
            return CHOOSING_MESSAGE_MODE
        else:
            await update.message.reply_text(
                f"✅ Выбран получатель:\n\n"
                f"{recipients_list}\n\n"
                f"📝 Шаг 2: Запись сообщения\n\n"
                f"Отправьте сообщение для получателя."
            )
            context.user_data['message_mode'] = 'single'
            return RECORDING_MESSAGE
    
    if update.message.text == "/continue":
        if not context.user_data.get('recipients'):
            await update.message.reply_text(
                "❌ Нет зарегистрированных получателей. Добавьте хотя бы одного."
            )
            return SELECTING_RECIPIENTS
        
        recipients_list = "\n".join([
            f"• {r.get('first_name', '')} {r.get('last_name', '')} (@{r.get('username', 'без username')})"
            for r in context.user_data['recipients']
        ])
        
        if len(context.user_data['recipients']) > 1:
            keyboard = [
                [InlineKeyboardButton("📝 Одно сообщение для всех", callback_data="msg_mode_single")],
                [InlineKeyboardButton("📝 Разные сообщения каждому", callback_data="msg_mode_multiple")]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)
            
            await update.message.reply_text(
                f"✅ Продолжаем с {len(context.user_data['recipients'])} получателями:\n\n"
                f"{recipients_list}\n\n"
                f"Выберите режим отправки:",
                reply_markup=reply_markup
            )
            return CHOOSING_MESSAGE_MODE
        else:
            await update.message.reply_text(
                f"✅ Продолжаем с получателем:\n\n"
                f"{recipients_list}\n\n"
                f"📝 Шаг 2: Запись сообщения\n\n"
                f"Отправьте сообщение для получателя."
            )
            context.user_data['message_mode'] = 'single'
            return RECORDING_MESSAGE
    
    # Обработка username
    text = update.message.text.strip()
    
    # Разделение по запятой или новой строке
    usernames = []
    if ',' in text:
        usernames = [u.strip().lstrip('@') for u in text.split(',')]
    else:
        usernames = [u.strip().lstrip('@') for u in text.split('\n')]
    
    for username in usernames:
        if not username:
            continue
        
        # Проверка, зарегистрирован ли пользователь
        user_data = db.get_user_by_username(username)
        
        if user_data:
            # Проверка на дубликаты
            if not any(r['username'] == username for r in context.user_data['recipients']):
                context.user_data['recipients'].append({
                    'id': user_data['user_id'],
                    'username': username,
                    'first_name': user_data['first_name'],
                    'last_name': user_data['last_name']
                })
                await update.message.reply_text(
                    f"✅ Добавлен: {user_data['first_name']} {user_data.get('last_name', '')} (@{username})"
                )
            else:
                await update.message.reply_text(f"⚠️ @{username} уже добавлен.")
        else:
            # Пользователь не зарегистрирован
            if username not in context.user_data['unregistered_users']:
                context.user_data['unregistered_users'].append(username)
                await update.message.reply_text(
                    f"⚠️ @{username} не зарегистрирован в боте."
                )
    
    await update.message.reply_text(
        f"\nВсего добавлено: {len(context.user_data['recipients'])}\n"
        f"Не зарегистрировано: {len(context.user_data['unregistered_users'])}\n\n"
        f"Продолжайте вводить username или отправьте /done"
    )
    
    return SELECTING_RECIPIENTS

async def record_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик записи сообщения"""
    message = update.message
    
    # Определение типа сообщения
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
        return RECORDING_MESSAGE
    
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
    
    return SELECTING_TIME

async def record_individual_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик записи индивидуальных сообщений"""
    message = update.message
    current_index = context.user_data['current_recipient_index']
    recipient = context.user_data['recipients'][current_index]
    
    # Сохранение сообщения для текущего получателя
    message_data = {}
    
    if message.text:
        message_data['type'] = 'text'
        message_data['content'] = message.text
    elif message.voice:
        message_data['type'] = 'voice'
        message_data['file_id'] = message.voice.file_id
    elif message.video_note:
        message_data['type'] = 'video_note'
        message_data['file_id'] = message.video_note.file_id
    elif message.video:
        message_data['type'] = 'video'
        message_data['file_id'] = message.video.file_id
    elif message.photo:
        message_data['type'] = 'photo'
        message_data['file_id'] = message.photo[-1].file_id
        message_data['content'] = message.caption
    elif message.document:
        message_data['type'] = 'document'
        message_data['file_id'] = message.document.file_id
        message_data['content'] = message.caption
    else:
        await message.reply_text("❌ Неподдерживаемый тип сообщения. Попробуйте снова.")
        return RECORDING_INDIVIDUAL_MESSAGES
    
    message_data['recipient_id'] = recipient['id']
    context.user_data['individual_messages'].append(message_data)
    
    await message.reply_text(
        f"✅ Сообщение для @{recipient['username']} записано!"
    )
    
    # Переход к следующему получателю
    context.user_data['current_recipient_index'] += 1
    
    if context.user_data['current_recipient_index'] < len(context.user_data['recipients']):
        next_recipient = context.user_data['recipients'][context.user_data['current_recipient_index']]
        await message.reply_text(
            f"📝 Сообщение для: {next_recipient['first_name']} {next_recipient.get('last_name', '')} (@{next_recipient['username']})\n\n"
            f"Отправьте сообщение для этого получателя:"
        )
        return RECORDING_INDIVIDUAL_MESSAGES
    else:
        # Все сообщения записаны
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
            f"✅ Все сообщения записаны! ({len(context.user_data['individual_messages'])} шт.)\n\n"
            f"⏱ Шаг 3: Выбор периода неактивности\n\n"
            f"Выберите, через какое время неактивности отправить сообщения:",
            reply_markup=reply_markup
        )
        
        return SELECTING_TIME

async def select_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик выбора времени"""
    query = update.callback_query
    await query.answer()
    
    time_map = {
        'time_5m': 5,
        'time_1h': 60,
        'time_1d': 1440,
        'time_3d': 4320,
        'time_1w': 10080,
        'time_1mo': 43200,
        'time_1y': 525600
    }
    
    if query.data == "time_custom":
        await query.edit_message_text(
            "⏱ Укажите свой период неактивности\n\n"
            "Отправьте число минут (от 5 до 2628000 - это 5 лет)\n"
            "Например: 120 (для 2 часов)"
        )
        context.user_data['awaiting_custom_time'] = True
        return SELECTING_TIME
    
    minutes = time_map.get(query.data)
    if minutes:
        context.user_data['inactive_period'] = minutes
        await query.edit_message_text(
            f"✅ Период неактивности установлен: {format_time(minutes)}\n\n"
            f"🏙 Шаг 4: Верификация\n\n"
            f"Укажите город, откуда вы родом. Получателям нужно будет "
            f"указать этот город для подтверждения знакомства с вами.\n\n"
            f"Введите название города:"
        )
        return SETTING_CITY
    
    return SELECTING_TIME

async def handle_custom_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик пользовательского времени"""
    if context.user_data.get('awaiting_custom_time'):
        try:
            minutes = int(update.message.text)
            if minutes < 5 or minutes > 2628000:
                await update.message.reply_text(
                    "❌ Период должен быть от 5 минут до 2628000 минут (5 лет).\n"
                    "Попробуйте снова:"
                )
                return SELECTING_TIME
            
            context.user_data['inactive_period'] = minutes
            context.user_data['awaiting_custom_time'] = False
            
            await update.message.reply_text(
                f"✅ Период неактивности установлен: {format_time(minutes)}\n\n"
                f"🏙 Шаг 4: Верификация\n\n"
                f"Укажите город, откуда вы родом. Получателям нужно будет "
                f"указать этот город для подтверждения знакомства с вами.\n\n"
                f"Введите название города:"
            )
            return SETTING_CITY
        except ValueError:
            await update.message.reply_text(
                "❌ Пожалуйста, введите число. Попробуйте снова:"
            )
            return SELECTING_TIME
    
    return SELECTING_TIME

async def set_city(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик установки города"""
    city = update.message.text.strip()
    
    if len(city) < 2:
        await update.message.reply_text(
            "❌ Название города слишком короткое. Попробуйте снова:"
        )
        return SETTING_CITY
    
    context.user_data['city'] = city
    
    # Сохранение города пользователя
    user = update.effective_user
    db.update_user(user_id=user.id, city=city)
    
    # Проверка режима сообщений
    if context.user_data.get('message_mode') == 'multiple':
        # Создание отдельного сообщения для каждого получателя
        for msg_data in context.user_data['individual_messages']:
            message_id = db.create_message(
                sender_id=user.id,
                city_verification=city,
                inactive_period=context.user_data['inactive_period'],
                message_type=msg_data['type'],
                message_content=msg_data.get('content'),
                file_id=msg_data.get('file_id')
            )
            
            # Добавление одного получателя для этого сообщения
            recipient = next(r for r in context.user_data['recipients'] if r['id'] == msg_data['recipient_id'])
            db.add_recipients(message_id, [recipient])
        
        recipients_count = len(context.user_data['recipients'])
        
        await update.message.reply_text(
            f"✅ Отложенные сообщения созданы!\n\n"
            f"📊 Параметры:\n"
            f"• Получателей: {recipients_count}\n"
            f"• Индивидуальных сообщений: {len(context.user_data['individual_messages'])}\n"
            f"• Период неактивности: {format_time(context.user_data['inactive_period'])}\n"
            f"• Город для верификации: {city}\n\n"
            f"Если вы не появитесь онлайн в течение указанного времени, "
            f"бот автоматически отправит ваши сообщения получателям.\n\n"
            f"Используйте /start для создания нового сообщения."
        )
    else:
        # Создание одного сообщения для всех получателей
        message_id = db.create_message(
            sender_id=user.id,
            city_verification=city,
            inactive_period=context.user_data['inactive_period'],
            message_type=context.user_data['message_type'],
            message_content=context.user_data.get('message_content'),
            file_id=context.user_data.get('file_id')
        )
        
        # Добавление получателей
        db.add_recipients(message_id, context.user_data['recipients'])
        
        recipients_count = len(context.user_data['recipients'])
        
        await update.message.reply_text(
            f"✅ Отложенное сообщение создано!\n\n"
            f"📊 Параметры:\n"
            f"• Получателей: {recipients_count}\n"
            f"• Период неактивности: {format_time(context.user_data['inactive_period'])}\n"
            f"• Город для верификации: {city}\n\n"
            f"Если вы не появитесь онлайн в течение указанного времени, "
            f"бот автоматически отправит ваше сообщение получателям.\n\n"
            f"Используйте /start для создания нового сообщения."
        )
    
    # Очистка данных пользователя
    context.user_data.clear()
    
    return ConversationHandler.END

async def verify_city_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик верификации города с подсчетом попыток"""
    user_city = update.message.text.strip()
    message_id = context.user_data.get('verifying_message_id')
    recipient_id = context.user_data.get('verifying_recipient_id')
    correct_city = context.user_data.get('city_verification')
    
    if not message_id or not correct_city:
        await update.message.reply_text(
            "❌ Ошибка верификации. Используйте /start"
        )
        context.user_data.clear()
        return ConversationHandler.END
    
    # Проверка города
    if normalize_city(user_city) == normalize_city(correct_city):
        # Верификация успешна
        db.mark_recipient_verified(recipient_id, message_id)
        
        # Получение сообщения из базы
        message_data = db.get_message_by_id(message_id)
        
        if message_data:
            sender_name = f"{message_data['sender_first_name']} {message_data.get('sender_last_name', '')}".strip()
            
            await update.message.reply_text(
                f"✅ Верификация успешна!\n\n"
                f"📬 Сообщение от {sender_name}:"
            )
            
            # Отправка сообщения
            await send_stored_message(update, context, message_data)
            
            # Отметка о доставке
            db.mark_recipient_delivered(recipient_id, message_id)
            
            # Проверка, все ли получатели получили сообщение
            remaining = db.get_message_recipients(message_id)
            if not remaining:
                db.mark_message_sent(message_id)
        
        context.user_data.clear()
        return ConversationHandler.END
    else:
        # Неверный город - увеличиваем счетчик попыток
        attempts = db.increment_verification_attempts(recipient_id, message_id)
        
        if attempts >= 5:
            # Превышено количество попыток
            db.cancel_message_for_recipient(recipient_id, message_id)
            
            await update.message.reply_text(
                "❌ Превышено количество попыток верификации (5).\n\n"
                "Сообщение удалено и больше недоступно для просмотра.\n\n"
                "Используйте /start для возврата в меню."
            )
            
            context.user_data.clear()
            return ConversationHandler.END
        else:
            # Осталось попыток
            remaining = 5 - attempts
            await update.message.reply_text(
                f"❌ Неверный город. Попробуйте снова.\n\n"
                f"Осталось попыток: {remaining}\n\n"
                f"Подсказка: город, откуда родом отправитель"
            )
            return AWAITING_VERIFICATION

async def send_stored_message(update: Update, context: ContextTypes.DEFAULT_TYPE, message_data: dict):
    """Отправка сохраненного сообщения"""
    chat_id = update.effective_chat.id
    msg_type = message_data['message_type']
    
    try:
        if msg_type == 'text':
            await context.bot.send_message(chat_id=chat_id, text=message_data['message_content'])
        elif msg_type == 'voice':
            await context.bot.send_voice(chat_id=chat_id, voice=message_data['file_id'])
        elif msg_type == 'video_note':
            await context.bot.send_video_note(chat_id=chat_id, video_note=message_data['file_id'])
        elif msg_type == 'video':
            await context.bot.send_video(
                chat_id=chat_id, 
                video=message_data['file_id'],
                caption=message_data.get('message_content')
            )
        elif msg_type == 'photo':
            await context.bot.send_photo(
                chat_id=chat_id,
                photo=message_data['file_id'],
                caption=message_data.get('message_content')
            )
        elif msg_type == 'document':
            await context.bot.send_document(
                chat_id=chat_id,
                document=message_data['file_id'],
                caption=message_data.get('message_content')
            )
    except Exception as e:
        logger.error(f"Ошибка отправки сообщения: {e}")
        await context.bot.send_message(
            chat_id=chat_id,
            text="❌ Произошла ошибка при отправке сообщения."
        )

async def check_inactive_users(context: ContextTypes.DEFAULT_TYPE):
    """Проверка неактивных пользователей и отправка сообщений"""
    logger.info("Проверка неактивных пользователей...")
    
    pending_messages = db.get_pending_messages()
    
    for message in pending_messages:
        last_seen = datetime.fromisoformat(message['last_seen'])
        inactive_period = timedelta(minutes=message['inactive_period'])
        time_since_last_seen = datetime.now() - last_seen
        
        if time_since_last_seen >= inactive_period:
            # Пользователь неактивен достаточно долго
            recipients = db.get_message_recipients(message['id'])
            sender_name = f"{message['sender_first_name']} {message.get('sender_last_name', '')}".strip()
            
            for recipient in recipients:
                try:
                    # Создание кнопок для получателя
                    keyboard = [
                        [InlineKeyboardButton("📖 Прочесть", callback_data=f"read_msg_{message['id']}_{recipient['recipient_id']}")],
                        [InlineKeyboardButton("❌ Отменить", callback_data=f"cancel_msg_{message['id']}_{recipient['recipient_id']}")]
                    ]
                    reply_markup = InlineKeyboardMarkup(keyboard)
                    
                    # Отправка уведомления с кнопками
                    await context.bot.send_message(
                        chat_id=recipient['recipient_id'],
                        text=f"📬 Вам пришло сообщение от {sender_name}!\n\n"
                             f"Отправитель не был онлайн в течение {format_time(message['inactive_period'])}.\n\n"
                             f"Что вы хотите сделать?",
                        reply_markup=reply_markup
                    )
                    logger.info(f"Уведомление отправлено пользователю {recipient['recipient_id']}")
                    
                except Exception as e:
                    logger.error(f"Ошибка отправки уведомления: {e}")

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Отмена текущей операции"""
    context.user_data.clear()
    await update.message.reply_text(
        "❌ Операция отменена.\n\n"
        "Используйте /start для начала работы."
    )
    return ConversationHandler.END

def main():
    """Запуск бота"""
    token = os.getenv('BOT_TOKEN')
    
    if not token:
        logger.error("BOT_TOKEN не найден в переменных окружения!")
        return
    
    # Создание приложения
    application = Application.builder().token(token).build()
    
    # Настройка планировщика для проверки неактивных пользователей
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        check_inactive_users,
        'interval',
        minutes=5,
        args=[application]
    )
    scheduler.start()
    
    # Обработчик разговора
    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler('start', start),
            CallbackQueryHandler(button_handler)
        ],
        states={
            SELECTING_RECIPIENTS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, select_recipients)
            ],
            CHOOSING_MESSAGE_MODE: [
                CallbackQueryHandler(button_handler)
            ],
            RECORDING_MESSAGE: [
                MessageHandler(filters.ALL & ~filters.COMMAND, record_message)
            ],
            RECORDING_INDIVIDUAL_MESSAGES: [
                MessageHandler(filters.ALL & ~filters.COMMAND, record_individual_messages)
            ],
            SELECTING_TIME: [
                CallbackQueryHandler(button_handler),
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_custom_time)
            ],
            SETTING_CITY: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, set_city)
            ],
            AWAITING_VERIFICATION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, verify_city_handler)
            ]
        },
        fallbacks=[CommandHandler('cancel', cancel)],
        allow_reentry=True
    )
    
    application.add_handler(conv_handler)
    
    # Запуск бота
    logger.info("Бот запущен!")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()
