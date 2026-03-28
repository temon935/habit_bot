import logging
from datetime import date
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler
from telegram.constants import ParseMode

from db.database import get_db
from db.queries import UserQueries, HabitQueries, HabitLogQueries
from bot.keyboards import get_main_menu, get_back_button, get_confirmation_keyboard, get_edit_menu, get_target_keyboard
from bot.states import States
from bot.utils import format_habit_message, get_motivational_message

logger = logging.getLogger(__name__)


class HabitBotHandlers:
    """Обработчики команд бота"""

    def __init__(self):
        self.user_queries = UserQueries()
        self.habit_queries = HabitQueries()
        self.habit_log_queries = HabitLogQueries()

    # ========== Базовые команды ==========

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Обработчик команды /start"""
        user = update.effective_user

        db = get_db()
        try:
            db_user = self.user_queries.get_or_create_user(
                db,
                user.id,
                user.username,
                user.first_name
            )

            # Проверяем, есть ли привычки
            habits = self.user_queries.get_user_habits(db, user.id)

            if not habits:
                # Нет привычек - просим добавить первую
                welcome_text = f"""
🔥 *Привет, {user.first_name}! Я HabitLingo — твой персональный трекер привычек!*

Я помогу тебе превратить скучные дела в увлекательную игру. Каждый день, выполняя привычки, ты будешь собирать стрики и прокачивать свою дисциплину.

🎯 *С чего начнем?*

Добавь свою первую привычку. Например:
• Пить 2 литра воды
• Читать 30 минут
• Сделать зарядку

Просто напиши название привычки, и я добавлю её в твой список!
"""
                await update.message.reply_text(
                    welcome_text,
                    parse_mode=ParseMode.MARKDOWN
                )
                return States.WAITING_FOR_FIRST_HABIT

            else:
                # Есть привычки - показываем меню
                await update.message.reply_text(
                    f"С возвращением, {user.first_name}! 👋\n\nВыбери действие:",
                    reply_markup=get_main_menu()
                )
                return ConversationHandler.END
        finally:
            db.close()

    async def menu(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Показать главное меню"""
        query = update.callback_query
        await query.answer()

        await query.edit_message_text(
            "📋 *Главное меню*\n\nВыбери действие:",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_main_menu()
        )

    # ========== Добавление привычки ==========

    async def add_habit_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Начать добавление привычки"""
        query = update.callback_query
        await query.answer()

        await query.edit_message_text(
            "✏️ *Добавление новой привычки*\n\nНапиши название привычки:",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_back_button()
        )
        return States.WAITING_FOR_HABIT_NAME

    async def add_habit_name(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Получить название привычки"""
        habit_name = update.message.text
        context.user_data['temp_habit_name'] = habit_name

        await update.message.reply_text(
            f"Отлично! Привычка *{habit_name}*\n\n"
            f"Сколько дней в неделю ты планируешь выполнять?\n"
            f"(1-7, по умолчанию 7)",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_target_keyboard()
        )
        return States.WAITING_FOR_HABIT_TARGET

    async def add_habit_target(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Сохранить привычку"""
        query = update.callback_query
        await query.answer()

        target = int(query.data.split('_')[1])
        habit_name = context.user_data.get('temp_habit_name')
        user = update.effective_user

        db = get_db()
        try:
            habit = self.habit_queries.create_habit(db, user.id, habit_name, target)

            await query.edit_message_text(
                f"✅ *Привычка создана!*\n\n"
                f"📌 Название: {habit.name}\n"
                f"🎯 Цель: {habit.target_days} дней в неделю\n\n"
                f"Не забудь отметить её сегодня!",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=get_main_menu()
            )
        finally:
            db.close()

        # Очищаем временные данные
        context.user_data.pop('temp_habit_name', None)
        return ConversationHandler.END

    # ========== Просмотр привычек ==========

    async def view_habits(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Показать все привычки"""
        query = update.callback_query
        await query.answer()

        user = update.effective_user

        db = get_db()
        try:
            habits = self.user_queries.get_user_habits(db, user.id)

            if not habits:
                await query.edit_message_text(
                    "📭 *У тебя пока нет привычек*\n\n"
                    "Добавь первую через главное меню!",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=get_main_menu()
                )
                return

            message = "*📊 Твои привычки*\n\n"
            for habit in habits:
                # Проверяем, выполнена ли сегодня
                is_completed = self.habit_log_queries.check_habit_today(db, habit.id)
                message += format_habit_message(habit, is_completed)
                message += "\n" + "-" * 30 + "\n"

            await query.edit_message_text(
                message,
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=get_main_menu()
            )
        finally:
            db.close()

    # ========== Отметка выполнения ==========

    async def check_habit_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Начать процесс отметки привычки"""
        query = update.callback_query
        await query.answer()

        user = update.effective_user

        db = get_db()
        try:
            habits = self.user_queries.get_user_habits(db, user.id)

            if not habits:
                await query.edit_message_text(
                    "📭 *У тебя пока нет привычек*\n\n"
                    "Сначала добавь привычку!",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=get_main_menu()
                )
                return ConversationHandler.END

            # Создаем клавиатуру с привычками
            keyboard = []
            for habit in habits:
                keyboard.append([InlineKeyboardButton(habit.name, callback_data=f"check_{habit.id}")])
            keyboard.append([InlineKeyboardButton("↩️ Назад", callback_data="back_to_menu")])

            await query.edit_message_text(
                "✅ *Отметить выполнение*\n\n"
                "Выбери привычку, которую выполнил:",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
            return States.SELECTING_HABIT_TO_CHECK
        finally:
            db.close()

    async def check_habit_execute(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Отметить выполнение привычки"""
        query = update.callback_query
        await query.answer()

        habit_id = int(query.data.split('_')[1])

        db = get_db()
        try:
            habit = self.user_queries.get_habit_by_id(db, habit_id, update.effective_user.id)
            if not habit:
                await query.edit_message_text(
                    "❌ *Ошибка*: Привычка не найдена",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=get_main_menu()
                )
                return ConversationHandler.END

            # Проверяем, не отмечена ли уже сегодня
            already_checked = self.habit_log_queries.check_habit_today(db, habit_id)
            if already_checked:
                await query.edit_message_text(
                    f"⚠️ *Ты уже отметил(а) '{habit.name}' сегодня!*\n\n"
                    f"Приходи завтра за новым стриком! 🎯",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=get_main_menu()
                )
                return ConversationHandler.END

            # Отмечаем выполнение
            log = self.habit_log_queries.mark_habit(db, habit_id)

            # Получаем обновленную информацию о стрике
            db.refresh(habit)

            motivation = get_motivational_message(habit.current_streak)

            await query.edit_message_text(
                f"✅ *Отлично!* Ты выполнил(а): *{habit.name}*\n\n"
                f"🔥 Текущий стрик: {habit.current_streak} {'дней' if habit.current_streak != 1 else 'день'}\n"
                f"🏆 Лучший стрик: {habit.best_streak} {'дней' if habit.best_streak != 1 else 'день'}\n\n"
                f"{motivation}",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=get_main_menu()
            )
        finally:
            db.close()

        return ConversationHandler.END

    # ========== Редактирование привычки ==========

    async def edit_habits_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Начать редактирование привычки"""
        query = update.callback_query
        await query.answer()

        user = update.effective_user

        db = get_db()
        try:
            habits = self.user_queries.get_user_habits(db, user.id)

            if not habits:
                await query.edit_message_text(
                    "📭 *Нет привычек для редактирования*",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=get_main_menu()
                )
                return ConversationHandler.END

            # Создаем клавиатуру с привычками
            keyboard = []
            for habit in habits:
                keyboard.append([InlineKeyboardButton(habit.name, callback_data=f"edit_select_{habit.id}")])
            keyboard.append([InlineKeyboardButton("↩️ Назад", callback_data="back_to_menu")])

            await query.edit_message_text(
                "✏️ *Редактирование привычки*\n\n"
                "Выбери привычку для редактирования:",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
            return States.SELECTING_HABIT_TO_EDIT
        finally:
            db.close()

    async def edit_habit_menu(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Показать меню редактирования привычки"""
        query = update.callback_query
        await query.answer()

        habit_id = int(query.data.split('_')[2])
        context.user_data['editing_habit_id'] = habit_id

        db = get_db()
        try:
            habit = self.user_queries.get_habit_by_id(db, habit_id, update.effective_user.id)

            await query.edit_message_text(
                f"✏️ *Редактирование:* {habit.name}\n\n"
                f"Что хочешь изменить?",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=get_edit_menu()
            )
            return States.SELECTING_HABIT_TO_EDIT
        finally:
            db.close()

    async def edit_habit_name_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Начать изменение названия"""
        query = update.callback_query
        await query.answer()

        await query.edit_message_text(
            "📝 *Введи новое название привычки:*",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_back_button()
        )
        return States.WAITING_FOR_EDIT_HABIT_NAME

    async def edit_habit_name_execute(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Сохранить новое название"""
        new_name = update.message.text
        habit_id = context.user_data.get('editing_habit_id')

        db = get_db()
        try:
            self.habit_queries.update_habit_name(db, habit_id, new_name)

            await update.message.reply_text(
                f"✅ *Название изменено на:* {new_name}",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=get_main_menu()
            )
        finally:
            db.close()

        context.user_data.pop('editing_habit_id', None)
        return ConversationHandler.END

    async def edit_habit_target_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Начать изменение цели"""
        query = update.callback_query
        await query.answer()

        await query.edit_message_text(
            "🎯 *Выбери новую цель (дней в неделе):*",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_target_keyboard()
        )
        return States.WAITING_FOR_EDIT_TARGET

    async def edit_habit_target_execute(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Сохранить новую цель"""
        query = update.callback_query
        await query.answer()

        new_target = int(query.data.split('_')[1])
        habit_id = context.user_data.get('editing_habit_id')

        db = get_db()
        try:
            self.habit_queries.update_habit_target(db, habit_id, new_target)

            await query.edit_message_text(
                f"✅ *Цель изменена на:* {new_target} дней в неделю",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=get_main_menu()
            )
        finally:
            db.close()

        context.user_data.pop('editing_habit_id', None)
        return ConversationHandler.END

    # ========== Удаление привычки ==========

    async def delete_habit_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Начать удаление привычки"""
        query = update.callback_query
        await query.answer()

        user = update.effective_user

        db = get_db()
        try:
            habits = self.user_queries.get_user_habits(db, user.id)

            if not habits:
                await query.edit_message_text(
                    "📭 *Нет привычек для удаления*",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=get_main_menu()
                )
                return ConversationHandler.END

            # Создаем клавиатуру с привычками
            keyboard = []
            for habit in habits:
                keyboard.append([InlineKeyboardButton(habit.name, callback_data=f"delete_select_{habit.id}")])
            keyboard.append([InlineKeyboardButton("↩️ Назад", callback_data="back_to_menu")])

            await query.edit_message_text(
                "🗑 *Удаление привычки*\n\n"
                "Выбери привычку для удаления:",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
            return States.SELECTING_HABIT_TO_DELETE
        finally:
            db.close()

    async def delete_habit_confirm(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Подтверждение удаления"""
        query = update.callback_query
        await query.answer()

        habit_id = int(query.data.split('_')[2])
        context.user_data['deleting_habit_id'] = habit_id

        db = get_db()
        try:
            habit = self.user_queries.get_habit_by_id(db, habit_id, update.effective_user.id)

            await query.edit_message_text(
                f"⚠️ *Точно удалить привычку '{habit.name}'?*\n\n"
                f"Все данные по ней будут потеряны!",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=get_confirmation_keyboard()
            )
            return States.CONFIRM_DELETE
        finally:
            db.close()

    async def delete_habit_execute(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Выполнить удаление"""
        query = update.callback_query
        await query.answer()

        if query.data == "confirm_yes":
            habit_id = context.user_data.get('deleting_habit_id')

            db = get_db()
            try:
                self.habit_queries.delete_habit(db, habit_id)

                await query.edit_message_text(
                    "🗑 *Привычка удалена*\n\n"
                    "Ты всегда можешь добавить новую!",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=get_main_menu()
                )
            finally:
                db.close()
        else:
            await query.edit_message_text(
                "❌ *Удаление отменено*",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=get_main_menu()
            )

        context.user_data.pop('deleting_habit_id', None)
        return ConversationHandler.END

    # ========== Статистика ==========

    async def my_stats(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Показать статистику пользователя"""
        query = update.callback_query
        await query.answer()

        user = update.effective_user

        db = get_db()
        try:
            habits = self.user_queries.get_user_habits(db, user.id)

            if not habits:
                await query.edit_message_text(
                    "📭 *Нет данных для статистики*\n\n"
                    "Добавь привычки, чтобы начать отслеживать прогресс!",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=get_main_menu()
                )
                return

            total_habits = len(habits)
            total_completions = 0
            best_streak_global = 0
            active_streaks = 0

            for habit in habits:
                stats = self.habit_log_queries.get_habit_stats(db, habit.id)
                total_completions += stats['total_completions']
                if habit.best_streak > best_streak_global:
                    best_streak_global = habit.best_streak
                if habit.current_streak > 0:
                    active_streaks += 1

            # Подсчет выполненных сегодня
            completed_today = 0
            for habit in habits:
                if self.habit_log_queries.check_habit_today(db, habit.id):
                    completed_today += 1

            message = f"""
📊 *Твоя статистика*

🏆 *Активных привычек:* {total_habits}
✅ *Выполнено сегодня:* {completed_today}/{total_habits}
📅 *Всего отметок:* {total_completions}
🔥 *Текущих стриков:* {active_streaks}
👑 *Лучший стрик:* {best_streak_global} дней

Продолжай держать ритм! 🚀
"""

            await query.edit_message_text(
                message,
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=get_main_menu()
            )
        finally:
            db.close()

    # ========== Обработка отмены ==========

    async def cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Отмена текущего действия"""
        await update.message.reply_text(
            "❌ *Действие отменено*",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_main_menu()
        )
        return ConversationHandler.END