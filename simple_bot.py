import logging
import json
import calendar
import asyncio
from datetime import datetime, date, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ConversationHandler
from telegram.constants import ParseMode
from apscheduler.schedulers.background import BackgroundScheduler
import pytz
from config import TOKEN
from db.database import init_db, get_db
from db.models import User, Habit, HabitLog

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

# Состояния
WAITING_FOR_HABIT_NAME = 1
WAITING_FOR_FREQUENCY = 2
WAITING_FOR_CUSTOM_DAYS = 3
WAITING_FOR_TIMES_PER_WEEK = 4
WAITING_FOR_EDIT_HABIT_SELECT = 5
WAITING_FOR_EDIT_NAME = 6
WAITING_FOR_EDIT_FREQUENCY = 7
WAITING_FOR_EDIT_CUSTOM_DAYS = 8
WAITING_FOR_EDIT_TIMES_PER_WEEK = 9
WAITING_FOR_EDIT_STREAK = 10


# ========== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ==========

def get_frequency_text(frequency_type: str, custom_days: str = None, times_per_week: int = None) -> str:
    if frequency_type == "daily":
        return "каждый день"
    elif frequency_type == "weekdays":
        return "по будням"
    elif frequency_type == "weekends":
        return "по выходным"
    elif frequency_type == "custom_days":
        days_map = {0: "Пн", 1: "Вт", 2: "Ср", 3: "Чт", 4: "Пт", 5: "Сб", 6: "Вс"}
        days = json.loads(custom_days)
        days_text = ", ".join([days_map[d] for d in days])
        return days_text
    elif frequency_type == "times_per_week":
        return f"{times_per_week} раз(а) в неделю"
    return "каждый день"


def update_user_crystals(db, user_id: int, current_streak: int) -> int:
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        return 0
    crystals_earned = current_streak // 50
    if crystals_earned > user.crystals:
        new_crystals = min(crystals_earned, 2)
        earned = new_crystals - user.crystals
        if earned > 0:
            user.crystals = new_crystals
            user.last_crystal_earned = datetime.now()
            db.commit()
            return earned
    return 0


def get_celebration_title(streak: int) -> str:
    if streak == 1:
        return "Первый шаг!"
    elif streak == 7:
        return "Целая неделя!"
    elif streak == 14:
        return "Две недели!"
    elif streak == 30:
        return "Месяц! Ты супер!"
    elif streak == 50:
        return "50 дней! +1 кристалл"
    elif streak == 100:
        return "100 дней! Ты легенда!"
    return "Отлично!"


def get_main_menu(crystals: int = 0, streak: int = 0):
    crystals_icons = "💎" * crystals + "⬜" * (2 - crystals)
    keyboard = [
        [InlineKeyboardButton("📊 Мои привычки", callback_data="view")],
        [InlineKeyboardButton("✅ Отметить выполнение", callback_data="check")],
        [InlineKeyboardButton("➕ Добавить привычку", callback_data="add")],
        [InlineKeyboardButton("⚙️ Настройки", callback_data="settings")],
    ]
    return InlineKeyboardMarkup(keyboard), f"Серия: 🔥 {streak} дней\nКристаллы: {crystals_icons}"


def get_settings_menu():
    keyboard = [
        [InlineKeyboardButton("✏️ Редактировать привычку", callback_data="edit_habit")],
        [InlineKeyboardButton("🗑 Удалить привычку", callback_data="delete")],
        [InlineKeyboardButton("📊 Статистика", callback_data="stats_menu")],
        [InlineKeyboardButton("💎 Кристаллы", callback_data="crystals")],
        [InlineKeyboardButton("◀️ Назад в меню", callback_data="menu")],
    ]
    return InlineKeyboardMarkup(keyboard)


def get_edit_habit_menu(habit_name: str, current_streak: int):
    keyboard = [
        [InlineKeyboardButton("📝 Изменить название", callback_data="edit_name")],
        [InlineKeyboardButton("📅 Изменить частоту", callback_data="edit_freq")],
        [InlineKeyboardButton(f"🔥 Изменить серию ({current_streak} дн.)", callback_data="edit_streak")],
        [InlineKeyboardButton("◀️ Назад", callback_data="settings")],
    ]
    return InlineKeyboardMarkup(keyboard)


def get_frequency_keyboard():
    keyboard = [
        [InlineKeyboardButton("📅 Каждый день", callback_data="freq_daily")],
        [InlineKeyboardButton("🏢 По будням", callback_data="freq_weekdays")],
        [InlineKeyboardButton("🎉 По выходным", callback_data="freq_weekends")],
        [InlineKeyboardButton("📆 Выбрать дни", callback_data="freq_custom")],
        [InlineKeyboardButton("🔄 N раз в неделю", callback_data="freq_times")],
    ]
    return InlineKeyboardMarkup(keyboard)


def get_days_keyboard(selected_days=None):
    if selected_days is None:
        selected_days = []
    days = [("Пн", 0), ("Вт", 1), ("Ср", 2), ("Чт", 3), ("Пт", 4), ("Сб", 5), ("Вс", 6)]
    keyboard = []
    row = []
    for name, value in days:
        emoji = "✅ " if value in selected_days else "⬜️ "
        row.append(InlineKeyboardButton(f"{emoji}{name}", callback_data=f"day_{value}"))
        if len(row) == 3:
            keyboard.append(row)
            row = []
    if row:
        keyboard.append(row)
    keyboard.append([InlineKeyboardButton("✅ Готово", callback_data="days_done")])
    return InlineKeyboardMarkup(keyboard)


def get_back_button(text="◀️ Назад", callback="menu"):
    return InlineKeyboardMarkup([[InlineKeyboardButton(text, callback_data=callback)]])


def get_confirmation_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Да", callback_data="confirm_yes"),
        InlineKeyboardButton("❌ Нет", callback_data="confirm_no")
    ]])


# ========== ГРАФИКИ И СТАТИСТИКА ==========

def generate_heatmap_calendar(today: date, marks_by_date: dict, total_habits: int) -> str:
    """Генерирует текстовый календарь выполнения"""
    month_names = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
                   "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]

    # Получаем первый день месяца
    first_day = today.replace(day=1)
    start_date = first_day - timedelta(days=first_day.weekday())

    # Получаем последний день месяца
    if today.month == 12:
        last_day = today.replace(day=31)
    else:
        last_day = today.replace(month=today.month + 1, day=1) - timedelta(days=1)

    end_date = last_day
    while end_date.weekday() != 6:
        end_date += timedelta(days=1)

    # Создаём календарь
    calendar_lines = []
    current_date = start_date

    # Заголовок с днями недели
    header = "Пн Вт Ср Чт Пт Сб Вс"
    calendar_lines.append(header)

    while current_date <= end_date:
        week_line = ""
        for _ in range(7):
            if current_date.month == today.month:
                if current_date > today:
                    week_line += "⏳ "  # будущие дни
                elif current_date in marks_by_date:
                    marks = marks_by_date[current_date]
                    if marks == total_habits:
                        week_line += "✅ "  # все привычки выполнены
                    elif marks > 0:
                        week_line += "⚠️ "  # часть выполнена
                    else:
                        week_line += "⭕️ "  # пропущено
                else:
                    week_line += "⬜️ "  # нет данных
            else:
                week_line += "   "
            current_date += timedelta(days=1)
        calendar_lines.append(week_line.strip())

    return "\n".join(calendar_lines)


async def show_stats_menu(update: Update, context):
    """Показать меню статистики"""
    query = update.callback_query
    await query.answer()

    keyboard = [
        [InlineKeyboardButton("📅 Календарь выполнения", callback_data="stats_heatmap")],
        [InlineKeyboardButton("📊 Статистика по дням", callback_data="stats_weekdays")],
        [InlineKeyboardButton("📈 Тренд выполнения", callback_data="stats_trend")],
        [InlineKeyboardButton("🏆 Сравнение привычек", callback_data="stats_comparison")],
        [InlineKeyboardButton("🌡 Тепловая карта", callback_data="stats_time")],
        [InlineKeyboardButton("🏅 Глобальная статистика", callback_data="stats_global")],
        [InlineKeyboardButton("◀️ Назад", callback_data="settings")],
    ]

    await query.edit_message_text(
        "📊 *Статистика и графики*\n\nВыбери что хочешь посмотреть:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def show_heatmap(update: Update, context):
    """Показать календарь выполнения"""
    query = update.callback_query
    await query.answer()
    user = update.effective_user

    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()

        if not habits:
            await query.edit_message_text(
                "📭 *Нет данных для отображения*\n\nДобавь привычки, чтобы увидеть календарь!",
                parse_mode=ParseMode.MARKDOWN
            )
            return

        # Собираем все отметки по дням за последние 60 дней
        today = date.today()
        start_date = today - timedelta(days=60)

        marks_by_date = {}
        for habit in habits:
            logs = db.query(HabitLog).filter(HabitLog.habit_id == habit.id).all()
            for log in logs:
                if log.date >= start_date:
                    marks_by_date[log.date] = marks_by_date.get(log.date, 0) + 1

        calendar_text = generate_heatmap_calendar(today, marks_by_date, len(habits))

        max_streak = max([h.current_streak for h in habits]) if habits else 0
        user_db = db.query(User).filter(User.id == user.id).first()

        month_names = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
                       "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]

        message = f"""📅 *Календарь {month_names[today.month - 1]} {today.year}*

{calendar_text}

🔥 Серия: {max_streak} дней
💎 Кристаллов: {user_db.crystals if user_db else 0}

✅ выполнено | ⭕️ пропущено | ⚠️ частично | ⬜️ нет данных | ⏳ будущее"""

        await query.edit_message_text(
            message,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_back_button("◀️ Назад", "stats_back")
        )

    finally:
        db.close()


async def show_weekday_stats(update: Update, context):
    """Показать статистику по дням недели"""
    query = update.callback_query
    await query.answer()
    user = update.effective_user

    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()

        if not habits:
            await query.edit_message_text(
                "📭 *Нет данных для статистики*",
                parse_mode=ParseMode.MARKDOWN
            )
            return

        weekday_data = {
            "Пн": {"done": 0, "total": 0},
            "Вт": {"done": 0, "total": 0},
            "Ср": {"done": 0, "total": 0},
            "Чт": {"done": 0, "total": 0},
            "Пт": {"done": 0, "total": 0},
            "Сб": {"done": 0, "total": 0},
            "Вс": {"done": 0, "total": 0},
        }

        days_order = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
        start_date = date.today() - timedelta(days=90)

        for habit in habits:
            logs = db.query(HabitLog).filter(HabitLog.habit_id == habit.id).all()
            for log in logs:
                if log.date >= start_date:
                    day_name = days_order[log.date.weekday()]
                    weekday_data[day_name]["done"] += 1
                    weekday_data[day_name]["total"] += 1

        current_date = start_date
        while current_date <= date.today():
            day_name = days_order[current_date.weekday()]
            weekday_data[day_name]["total"] += 1
            current_date += timedelta(days=1)

        message = "📊 *Статистика по дням недели*\n\n"

        best_day = None
        best_percent = 0
        worst_day = None
        worst_percent = 100

        for day in days_order:
            if weekday_data[day]["total"] > 0:
                percent = int(weekday_data[day]["done"] / weekday_data[day]["total"] * 100)
            else:
                percent = 0

            filled = int(percent / 10)
            bar = "█" * filled + "░" * (10 - filled)
            message += f"{day} {bar} {percent}% ({weekday_data[day]['done']}/{weekday_data[day]['total']})\n"

            if percent > best_percent:
                best_percent = percent
                best_day = day
            if percent < worst_percent:
                worst_percent = percent
                worst_day = day

        message += f"\n✨ Лучший день: {best_day} ({best_percent}%)"
        message += f"\n⚠️ Сложный день: {worst_day} ({worst_percent}%)"

        await query.edit_message_text(
            message,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_back_button("◀️ Назад", "stats_back")
        )

    finally:
        db.close()


async def show_trend_stats(update: Update, context):
    """Показать тренд выполнения по месяцам"""
    query = update.callback_query
    await query.answer()
    user = update.effective_user

    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()

        if not habits:
            await query.edit_message_text(
                "📭 *Нет данных для статистики*",
                parse_mode=ParseMode.MARKDOWN
            )
            return

        month_names = ["Янв", "Фев", "Мар", "Апр", "Май", "Июн",
                       "Июл", "Авг", "Сен", "Окт", "Ноя", "Дек"]

        trend_data = {}
        start_date = date.today() - timedelta(days=180)
        current = start_date

        while current <= date.today():
            month_key = f"{month_names[current.month - 1]}"
            if month_key not in trend_data:
                trend_data[month_key] = {"done": 0, "total": 0}

            for habit in habits:
                logs = db.query(HabitLog).filter(HabitLog.habit_id == habit.id).all()
                for log in logs:
                    if log.date.year == current.year and log.date.month == current.month:
                        trend_data[month_key]["done"] += 1

            days_in_month = calendar.monthrange(current.year, current.month)[1]
            trend_data[month_key]["total"] += days_in_month * len(habits)

            if current.month == 12:
                current = current.replace(year=current.year + 1, month=1, day=1)
            else:
                current = current.replace(month=current.month + 1, day=1)

        message = "📈 *Твой прогресс по месяцам*\n\n"

        month_list = list(trend_data.keys())
        percentages = []

        for month in month_list:
            if trend_data[month]["total"] > 0:
                percent = int(trend_data[month]["done"] / trend_data[month]["total"] * 100)
            else:
                percent = 0
            percentages.append(percent)

            filled = int(percent / 10)
            bar = "█" * filled + "░" * (10 - filled)
            message += f"{month} {bar} {percent}%\n"

        if len(percentages) >= 2:
            if percentages[-1] > percentages[-2]:
                trend_msg = "Прогресс растёт! 📈"
            elif percentages[-1] < percentages[-2]:
                trend_msg = "Нужно поднажать! 💪"
            else:
                trend_msg = "Стабильность — признак мастерства! 🎯"
        else:
            trend_msg = "Продолжай отслеживать прогресс! 🌟"

        message += f"\n🔥 {trend_msg}"

        await query.edit_message_text(
            message,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_back_button("◀️ Назад", "stats_back")
        )

    finally:
        db.close()


async def show_habit_comparison(update: Update, context):
    """Показать сравнение привычек"""
    query = update.callback_query
    await query.answer()
    user = update.effective_user

    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()

        if not habits:
            await query.edit_message_text(
                "📭 *Нет привычек для сравнения*",
                parse_mode=ParseMode.MARKDOWN
            )
            return

        habits_data = []
        for habit in habits:
            habits_data.append({
                "name": habit.name,
                "streak": habit.current_streak
            })

        habits_data.sort(key=lambda x: x["streak"], reverse=True)

        message = "🏆 *Рейтинг привычек*\n\n"

        for i, habit in enumerate(habits_data, 1):
            filled = int(habit["streak"] / 50 * 10) if habit["streak"] < 50 else 10
            bar = "█" * filled + "░" * (10 - filled)

            if i == 1:
                medal = "🥇"
            elif i == 2:
                medal = "🥈"
            elif i == 3:
                medal = "🥉"
            else:
                medal = f"{i}."

            message += f"{medal} *{habit['name']}* {bar} {habit['streak']} дн.\n"

        if habits_data:
            best = habits_data[0]
            message += f"\n💡 *Совет:* {best['name']} — твой лидер! Продолжай в том же духе!"

        await query.edit_message_text(
            message,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_back_button("◀️ Назад", "stats_back")
        )

    finally:
        db.close()


async def show_time_heatmap(update: Update, context):
    """Показать тепловую карту времени дня"""
    query = update.callback_query
    await query.answer()
    user = update.effective_user

    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()

        if not habits:
            await query.edit_message_text(
                "📭 *Нет данных для статистики*",
                parse_mode=ParseMode.MARKDOWN
            )
            return

        time_data = {}
        for hour in range(0, 24, 2):
            time_data[f"{hour:02d}-{hour + 2:02d}"] = 0

        start_date = date.today() - timedelta(days=30)

        for habit in habits:
            logs = db.query(HabitLog).filter(HabitLog.habit_id == habit.id).all()
            for log in logs:
                if log.date >= start_date:
                    hour = log.created_at.hour
                    hour_range = f"{hour - (hour % 2):02d}-{(hour - (hour % 2)) + 2:02d}"
                    if hour_range in time_data:
                        time_data[hour_range] += 1

        max_value = max(time_data.values()) if time_data.values() else 1
        peak_hours = max(time_data, key=time_data.get)
        peak_value = time_data[peak_hours]

        message = "🌡 *Твоя активность по часам*\n\n"

        for hour_range, count in time_data.items():
            percentage = int(count / max_value * 100) if max_value > 0 else 0
            filled = int(percentage / 10)
            bar = "█" * filled + "░" * (10 - filled)
            message += f"{hour_range} {bar} {percentage}%\n"

        message += f"\n✨ Пик активности: {peak_hours} ({peak_value} отметок)"

        await query.edit_message_text(
            message,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_back_button("◀️ Назад", "stats_back")
        )

    finally:
        db.close()


async def show_global_stats(update: Update, context):
    """Показать глобальную статистику"""
    query = update.callback_query
    await query.answer()
    user = update.effective_user

    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()
        user_db = db.query(User).filter(User.id == user.id).first()

        total_completions = 0
        best_streak_global = 0
        for habit in habits:
            logs_count = db.query(HabitLog).filter(HabitLog.habit_id == habit.id).count()
            total_completions += logs_count
            if habit.best_streak > best_streak_global:
                best_streak_global = habit.best_streak

        deleted_habits = db.query(Habit).filter(
            Habit.user_id == user.id,
            Habit.is_active == False
        ).count()

        days_in_bot = (date.today() - user_db.registered_at.date()).days if user_db.registered_at else 0

        if total_completions > 0 and days_in_bot > 0 and len(habits) > 0:
            productivity = min(100, int(total_completions / (days_in_bot * len(habits)) * 100))
        else:
            productivity = 0

        crystals_earned = (best_streak_global // 50) * 2 if best_streak_global >= 50 else 0

        message = f"""🏆 *Твои достижения за всё время*

📅 Всего дней в боте: {days_in_bot}
✅ Всего выполнений: {total_completions}
🔥 Самая длинная серия: {best_streak_global} дней
💎 Кристаллов получено: {crystals_earned}
🔄 Активных привычек: {len(habits)}
❌ Привычек удалено: {deleted_habits}

📊 Общая продуктивность: {productivity}%
{'🎖️ Ты в топе! Продолжай в том же духе!' if productivity > 85 else '💪 Продолжай улучшать результаты!'}"""

        await query.edit_message_text(
            message,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_back_button("◀️ Назад", "stats_back")
        )

    finally:
        db.close()


async def back_to_stats_menu(update: Update, context):
    """Вернуться в меню статистики"""
    query = update.callback_query
    await query.answer()
    await show_stats_menu(update, context)


# ========== АВТОМАТИЧЕСКИЕ ЗАДАЧИ ==========

async def check_missed_daily(app):
    """Ежедневная проверка пропущенных дней"""
    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.is_active == True).all()
        yesterday = date.today() - timedelta(days=1)

        for habit in habits:
            yesterday_log = db.query(HabitLog).filter(
                HabitLog.habit_id == habit.id,
                HabitLog.date == yesterday
            ).first()

            if not yesterday_log:
                user = db.query(User).filter(User.id == habit.user_id).first()

                if user and user.crystals > 0:
                    user.crystals -= 1
                    db.commit()

                    warning = "⚠️ Остался 1 кристалл! Береги его!" if user.crystals == 1 else "🛡️ Кристаллов больше нет. Следующий пропуск сбросит серию!"

                    await app.bot.send_message(
                        chat_id=habit.user_id,
                        text=f"💎 *Кристалл сохранил серию!*\n\n"
                             f"Ты пропустил(а) привычку *«{habit.name}»* вчера,\n"
                             f"но кристалл помог не сбросить серию.\n\n"
                             f"🔥 Серия: {habit.current_streak} дней\n"
                             f"💎 Осталось кристаллов: {user.crystals}/2\n\n"
                             f"{warning}",
                        parse_mode=ParseMode.MARKDOWN
                    )
                elif user:
                    old_streak = habit.current_streak
                    habit.current_streak = 0
                    db.commit()

                    await app.bot.send_message(
                        chat_id=habit.user_id,
                        text=f"⚠️ *СЕРИЯ ПРЕРВАНА!* ⚠️\n\n"
                             f"Ты пропустил(а) привычку *«{habit.name}»* вчера.\n"
                             f"У тебя не было кристаллов, чтобы сохранить серию.\n\n"
                             f"🔥 Было: {old_streak} дней\n"
                             f"📊 Начинаем новую серию сегодня!\n\n"
                             f"✨ Не сдавайся! Каждый день — новый старт!",
                        parse_mode=ParseMode.MARKDOWN
                    )
    finally:
        db.close()


async def send_daily_reminder(app):
    """Ежедневное напоминание о невыполненных привычках"""
    db = get_db()
    try:
        users = db.query(User).all()
        today = date.today()

        for user in users:
            habits = db.query(Habit).filter(
                Habit.user_id == user.id,
                Habit.is_active == True
            ).all()

            if not habits:
                continue

            incomplete = []
            for habit in habits:
                today_log = db.query(HabitLog).filter(
                    HabitLog.habit_id == habit.id,
                    HabitLog.date == today
                ).first()
                if not today_log:
                    incomplete.append(habit)

            if incomplete:
                habits_text = ""
                for habit in incomplete:
                    habits_text += f"• *{habit.name}* — серия: {habit.current_streak} дней\n"

                if user.crystals == 2:
                    crystal_status = "💎💎 У тебя есть 2 кристалла! Есть страховка на 2 пропуска."
                    warning = "🛡️ Если пропустишь — сохранится серия!"
                elif user.crystals == 1:
                    crystal_status = "💎 Остался 1 кристалл! Это последняя страховка."
                    warning = "⚠️ Береги его! Следующий пропуск будет защищён, но после этого кристаллов не останется."
                else:
                    crystal_status = "💔 Кристаллов нет! Серия под угрозой!"
                    warning = "🔥 Если пропустишь хотя бы один день — серия сбросится!"

                message = f"🌙 *Вечернее напоминание* 🌙\n\n"
                message += f"Сегодня ещё не выполнено:\n\n{habits_text}\n\n"
                message += f"{crystal_status}\n\n"
                message += f"{warning}\n\n"
                message += f"✨ У тебя есть время до полуночи! Не теряй свою серию! ✨"

                keyboard = [[InlineKeyboardButton("✅ Отметить выполнение", callback_data="check")]]

                await app.bot.send_message(
                    chat_id=user.id,
                    text=message,
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=InlineKeyboardMarkup(keyboard)
                )
    finally:
        db.close()


# ========== ОСНОВНЫЕ ОБРАБОТЧИКИ ==========

async def start(update: Update, context):
    user = update.effective_user
    db = get_db()
    try:
        existing_user = db.query(User).filter(User.id == user.id).first()
        if not existing_user:
            new_user = User(id=user.id, username=user.username, first_name=user.first_name)
            db.add(new_user)
            db.commit()
            logger.info(f"Новый пользователь: {user.first_name}")

        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()

        if not habits:
            await update.message.reply_text(
                f"🌟 *Привет, {user.first_name}!*\n\n"
                f"Я — твой помощник в создании полезных привычек.\n"
                f"Вместе мы будем отмечать каждый шаг вперёд!\n\n"
                f"🎯 *Давай добавим первую привычку?*\n\n"
                f"Напиши её название:\n"
                f"Например: «Пить воду», «Читать 30 минут», «Зарядка»",
                parse_mode=ParseMode.MARKDOWN
            )
            return WAITING_FOR_HABIT_NAME
        else:
            max_streak = max([h.current_streak for h in habits]) if habits else 0
            menu, header = get_main_menu(existing_user.crystals, max_streak)
            await update.message.reply_text(
                f"✨ С возвращением, {user.first_name}!\n\n{header}\n\nВыбери действие 👇",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=menu
            )
            return ConversationHandler.END
    finally:
        db.close()


async def show_settings(update: Update, context):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "⚙️ *Настройки*\n\nВыбери действие:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_settings_menu()
    )


async def add_habit_start(update: Update, context):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "✏️ *Добавление привычки*\n\nНапиши название привычки:",
        parse_mode=ParseMode.MARKDOWN
    )
    return WAITING_FOR_HABIT_NAME


async def add_habit_name(update: Update, context):
    if not update.message:
        return WAITING_FOR_HABIT_NAME
    habit_name = update.message.text
    context.user_data['temp_habit_name'] = habit_name
    await update.message.reply_text(
        f"Отлично! Привычка *«{habit_name}»* добавлена!\n\nТеперь выбери частоту:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_frequency_keyboard()
    )
    return WAITING_FOR_FREQUENCY


async def add_habit_frequency(update: Update, context):
    query = update.callback_query
    await query.answer()
    freq_type = query.data.split('_')[1]
    context.user_data['temp_frequency_type'] = freq_type
    if freq_type == "custom":
        context.user_data['temp_selected_days'] = []
        await query.edit_message_text("Отметь дни:", reply_markup=get_days_keyboard([]))
        return WAITING_FOR_CUSTOM_DAYS
    elif freq_type == "times":
        await query.edit_message_text("Сколько раз в неделю? (1-7):", parse_mode=ParseMode.MARKDOWN)
        return WAITING_FOR_TIMES_PER_WEEK
    else:
        return await save_habit(update, context, query)


async def add_habit_custom_days(update: Update, context):
    query = update.callback_query
    await query.answer()
    if query.data == "days_done":
        selected_days = context.user_data.get('temp_selected_days', [])
        if not selected_days:
            await query.edit_message_text("Выбери хотя бы один день!")
            return WAITING_FOR_CUSTOM_DAYS
        context.user_data['temp_custom_days'] = json.dumps(selected_days)
        return await save_habit(update, context, query)
    else:
        day = int(query.data.split('_')[1])
        selected = context.user_data.get('temp_selected_days', [])
        if day in selected:
            selected.remove(day)
        else:
            selected.append(day)
        context.user_data['temp_selected_days'] = selected
        await query.edit_message_text("Отметь дни:", reply_markup=get_days_keyboard(selected))
        return WAITING_FOR_CUSTOM_DAYS


async def add_habit_times_per_week(update: Update, context):
    if not update.message:
        return WAITING_FOR_TIMES_PER_WEEK
    try:
        times = int(update.message.text)
        if times < 1 or times > 7:
            await update.message.reply_text("Введи число от 1 до 7:")
            return WAITING_FOR_TIMES_PER_WEEK
        context.user_data['temp_times_per_week'] = times
        return await save_habit(update, context, None)
    except ValueError:
        await update.message.reply_text("Введи число от 1 до 7:")
        return WAITING_FOR_TIMES_PER_WEEK


async def save_habit(update: Update, context, query=None):
    user = update.effective_user
    habit_name = context.user_data.get('temp_habit_name')
    freq_type = context.user_data.get('temp_frequency_type')
    custom_days = context.user_data.get('temp_custom_days')
    times_per_week = context.user_data.get('temp_times_per_week')
    db = get_db()
    try:
        habit = Habit(
            user_id=user.id,
            name=habit_name,
            frequency_type=freq_type,
            custom_days=custom_days,
            times_per_week=times_per_week,
            created_at=datetime.now()
        )
        db.add(habit)
        db.commit()
        freq_text = get_frequency_text(freq_type, custom_days, times_per_week)
        message = f"✅ Привычка *«{habit_name}»* создана!\n\n📅 Режим: {freq_text}\n🔥 Серия: 0 дней\n\nПервый шаг уже сегодня? 🌟"
        if query:
            await query.edit_message_text(message, parse_mode=ParseMode.MARKDOWN)
        else:
            await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()
        max_streak = max([h.current_streak for h in habits]) if habits else 0
        user_db = db.query(User).filter(User.id == user.id).first()
        menu, header = get_main_menu(user_db.crystals, max_streak)
        if query:
            await query.message.reply_text(
                f"📋 *Главное меню*\n\n{header}\n\nВыбери действие 👇",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=menu
            )
        else:
            await update.message.reply_text(
                f"📋 *Главное меню*\n\n{header}\n\nВыбери действие 👇",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=menu
            )
        context.user_data.clear()
        return ConversationHandler.END
    finally:
        db.close()


# ========== РЕДАКТИРОВАНИЕ ПРИВЫЧКИ ==========

async def edit_habit_start(update: Update, context):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()
        if not habits:
            await query.edit_message_text("📭 *Нет привычек для редактирования*", parse_mode=ParseMode.MARKDOWN)
            return
        keyboard = []
        for habit in habits:
            keyboard.append([InlineKeyboardButton(habit.name, callback_data=f"edit_select_{habit.id}")])
        keyboard.append([InlineKeyboardButton("◀️ Назад", callback_data="settings")])
        await query.edit_message_text(
            "✏️ *Редактирование привычки*\n\nВыбери привычку:",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return WAITING_FOR_EDIT_HABIT_SELECT
    finally:
        db.close()


async def edit_habit_select(update: Update, context):
    query = update.callback_query
    await query.answer()
    habit_id = int(query.data.split('_')[2])
    context.user_data['editing_habit_id'] = habit_id
    db = get_db()
    try:
        habit = db.query(Habit).filter(Habit.id == habit_id).first()
        await query.edit_message_text(
            f"✏️ *Редактирование:* {habit.name}\n\nЧто хочешь изменить?",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=get_edit_habit_menu(habit.name, habit.current_streak)
        )
        return WAITING_FOR_EDIT_HABIT_SELECT
    finally:
        db.close()


async def edit_habit_name_start(update: Update, context):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "📝 *Введи новое название привычки:*\n\n(серия и рекорд сохранятся)",
        parse_mode=ParseMode.MARKDOWN
    )
    return WAITING_FOR_EDIT_NAME


async def edit_habit_name_execute(update: Update, context):
    if not update.message:
        return WAITING_FOR_EDIT_NAME
    new_name = update.message.text
    habit_id = context.user_data.get('editing_habit_id')
    db = get_db()
    try:
        habit = db.query(Habit).filter(Habit.id == habit_id).first()
        old_name = habit.name
        habit.name = new_name
        db.commit()
        await update.message.reply_text(
            f"✅ *Название изменено!*\n\nБыло: {old_name}\nСтало: {new_name}\n\n🔥 Серия сохранена: {habit.current_streak} дней",
            parse_mode=ParseMode.MARKDOWN
        )
        await show_settings_callback(update, context)
        return ConversationHandler.END
    finally:
        db.close()


async def edit_habit_streak_start(update: Update, context):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "🔥 *Изменить серию*\n\nВведи новое количество дней (0-9999):\n\n✨ *Для чего это нужно:*\n• Если пропустил день по уважительной причине\n• Если хочешь перенести серию из другого приложения\n\nВведи число:",
        parse_mode=ParseMode.MARKDOWN
    )
    return WAITING_FOR_EDIT_STREAK


async def edit_habit_streak_execute(update: Update, context):
    if not update.message:
        return WAITING_FOR_EDIT_STREAK
    try:
        new_streak = int(update.message.text)
        if new_streak < 0 or new_streak > 9999:
            await update.message.reply_text("Введи число от 0 до 9999:")
            return WAITING_FOR_EDIT_STREAK
        habit_id = context.user_data.get('editing_habit_id')
        user = update.effective_user
        db = get_db()
        try:
            habit = db.query(Habit).filter(Habit.id == habit_id, Habit.user_id == user.id).first()
            if not habit:
                await update.message.reply_text("❌ Привычка не найдена")
                return ConversationHandler.END
            old_streak = habit.current_streak
            habit.current_streak = new_streak
            if new_streak > habit.best_streak:
                habit.best_streak = new_streak
                record_msg = f"\n🏆 *Новый рекорд!* 🏆"
            else:
                record_msg = ""
            update_user_crystals(db, user.id, new_streak)
            db.commit()
            await update.message.reply_text(
                f"✅ *Серия изменена!*\n\nБыло: {old_streak} дней\nСтало: {new_streak} дней{record_msg}",
                parse_mode=ParseMode.MARKDOWN
            )
            await show_settings_callback(update, context)
            return ConversationHandler.END
        finally:
            db.close()
    except ValueError:
        await update.message.reply_text("Введи число (например: 150)")
        return WAITING_FOR_EDIT_STREAK


async def edit_habit_frequency_start(update: Update, context):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "📅 *Выбери новую частоту:*",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_frequency_keyboard()
    )
    return WAITING_FOR_EDIT_FREQUENCY


async def edit_habit_frequency_execute(update: Update, context):
    query = update.callback_query
    await query.answer()
    freq_type = query.data.split('_')[1]
    habit_id = context.user_data.get('editing_habit_id')
    if freq_type == "custom":
        context.user_data['temp_edit_custom_days'] = []
        await query.edit_message_text("Отметь дни:", reply_markup=get_days_keyboard([]))
        return WAITING_FOR_EDIT_CUSTOM_DAYS
    elif freq_type == "times":
        await query.edit_message_text("Сколько раз в неделю? (1-7):", parse_mode=ParseMode.MARKDOWN)
        return WAITING_FOR_EDIT_TIMES_PER_WEEK
    else:
        db = get_db()
        try:
            habit = db.query(Habit).filter(Habit.id == habit_id).first()
            habit.frequency_type = freq_type
            habit.custom_days = None
            habit.times_per_week = 7 if freq_type == "daily" else (5 if freq_type == "weekdays" else 2)
            db.commit()
            await query.edit_message_text(
                f"✅ *Частота изменена!*\n\nНовый режим: {get_frequency_text(freq_type)}",
                parse_mode=ParseMode.MARKDOWN
            )
            await show_settings_callback(update, context)
            return ConversationHandler.END
        finally:
            db.close()


async def edit_habit_custom_days(update: Update, context):
    query = update.callback_query
    await query.answer()
    if query.data == "days_done":
        selected_days = context.user_data.get('temp_edit_custom_days', [])
        if not selected_days:
            await query.edit_message_text("Выбери хотя бы один день!")
            return WAITING_FOR_EDIT_CUSTOM_DAYS
        habit_id = context.user_data.get('editing_habit_id')
        db = get_db()
        try:
            habit = db.query(Habit).filter(Habit.id == habit_id).first()
            habit.frequency_type = "custom_days"
            habit.custom_days = json.dumps(selected_days)
            habit.times_per_week = len(selected_days)
            db.commit()
            days_map = {0: "Пн", 1: "Вт", 2: "Ср", 3: "Чт", 4: "Пт", 5: "Сб", 6: "Вс"}
            days_text = ", ".join([days_map[d] for d in selected_days])
            await query.edit_message_text(
                f"✅ *Частота изменена!*\n\nНовый режим: {days_text}",
                parse_mode=ParseMode.MARKDOWN
            )
            await show_settings_callback(update, context)
            return ConversationHandler.END
        finally:
            db.close()
    else:
        day = int(query.data.split('_')[1])
        selected = context.user_data.get('temp_edit_custom_days', [])
        if day in selected:
            selected.remove(day)
        else:
            selected.append(day)
        context.user_data['temp_edit_custom_days'] = selected
        await query.edit_message_text("Отметь дни:", reply_markup=get_days_keyboard(selected))
        return WAITING_FOR_EDIT_CUSTOM_DAYS


async def edit_habit_times_per_week(update: Update, context):
    if not update.message:
        return WAITING_FOR_EDIT_TIMES_PER_WEEK
    try:
        times = int(update.message.text)
        if times < 1 or times > 7:
            await update.message.reply_text("Введи число от 1 до 7:")
            return WAITING_FOR_EDIT_TIMES_PER_WEEK
        habit_id = context.user_data.get('editing_habit_id')
        db = get_db()
        try:
            habit = db.query(Habit).filter(Habit.id == habit_id).first()
            habit.frequency_type = "times_per_week"
            habit.times_per_week = times
            db.commit()
            await update.message.reply_text(
                f"✅ *Частота изменена!*\n\nНовый режим: {times} раз(а) в неделю",
                parse_mode=ParseMode.MARKDOWN
            )
            await show_settings_callback(update, context)
            return ConversationHandler.END
        finally:
            db.close()
    except ValueError:
        await update.message.reply_text("Введи число от 1 до 7:")
        return WAITING_FOR_EDIT_TIMES_PER_WEEK


async def show_settings_callback(update: Update, context):
    user = update.effective_user
    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()
        max_streak = max([h.current_streak for h in habits]) if habits else 0
        user_db = db.query(User).filter(User.id == user.id).first()
        menu, header = get_main_menu(user_db.crystals, max_streak)
        await context.bot.send_message(
            chat_id=user.id,
            text=f"📋 *Главное меню*\n\n{header}\n\nВыбери действие 👇",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=menu
        )
    finally:
        db.close()


# ========== ОСТАЛЬНЫЕ ОБРАБОТЧИКИ ==========

async def view_habits(update: Update, context):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()
        if not habits:
            await query.edit_message_text("📭 *У тебя пока нет привычек*\n\nДобавь первую через меню!",
                                          parse_mode=ParseMode.MARKDOWN)
            return
        message = "*📊 Мои привычки*\n\n"
        for habit in habits:
            today_log = db.query(HabitLog).filter(HabitLog.habit_id == habit.id, HabitLog.date == date.today()).first()
            status = "✅" if today_log else "⭕️"
            freq_text = get_frequency_text(habit.frequency_type, habit.custom_days, habit.times_per_week)
            message += f"{status} *{habit.name}*\n   📅 {freq_text}\n   🔥 Серия: {habit.current_streak} дней\n   🏆 Рекорд: {habit.best_streak} дней\n\n"
        await query.edit_message_text(message, parse_mode=ParseMode.MARKDOWN, reply_markup=get_back_button())
    finally:
        db.close()


async def check_habit_start(update: Update, context):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()
        if not habits:
            await query.edit_message_text("📭 *Нет привычек для отметки*\n\nСначала добавь привычку!",
                                          parse_mode=ParseMode.MARKDOWN)
            return
        keyboard = []
        for habit in habits:
            today_log = db.query(HabitLog).filter(HabitLog.habit_id == habit.id, HabitLog.date == date.today()).first()
            status = "✅" if today_log else "⭕️"
            keyboard.append([InlineKeyboardButton(f"{status} {habit.name}", callback_data=f"check_{habit.id}")])
        keyboard.append([InlineKeyboardButton("◀️ Назад", callback_data="menu")])
        await query.edit_message_text("✅ *Отметить выполнение*\n\nВыбери привычку:", parse_mode=ParseMode.MARKDOWN,
                                      reply_markup=InlineKeyboardMarkup(keyboard))
    finally:
        db.close()


async def check_habit_execute(update: Update, context):
    query = update.callback_query
    await query.answer()
    habit_id = int(query.data.split('_')[1])
    user = update.effective_user
    db = get_db()
    try:
        habit = db.query(Habit).filter(Habit.id == habit_id, Habit.user_id == user.id).first()
        if not habit:
            await query.edit_message_text("❌ Привычка не найдена")
            return
        today_log = db.query(HabitLog).filter(HabitLog.habit_id == habit_id, HabitLog.date == date.today()).first()
        if today_log:
            await query.edit_message_text(
                f"⚠️ Ты уже отмечал(а) *«{habit.name}»* сегодня.\nЗавтра новый день! 🌟",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=get_back_button()
            )
            return
        log = HabitLog(habit_id=habit_id, date=date.today())
        db.add(log)
        yesterday = date.today() - timedelta(days=1)
        yesterday_log = db.query(HabitLog).filter(HabitLog.habit_id == habit_id, HabitLog.date == yesterday).first()
        if yesterday_log:
            habit.current_streak += 1
        else:
            habit.current_streak = 1
        if habit.current_streak > habit.best_streak:
            habit.best_streak = habit.current_streak
        crystals_earned = update_user_crystals(db, user.id, habit.current_streak)
        db.commit()
        title = get_celebration_title(habit.current_streak)
        extra = f"\n\n💎 *+{crystals_earned} кристалл!*" if crystals_earned > 0 else ""
        await query.edit_message_text(
            f"✨ *{title}* ✨\n\n✅ *«{habit.name}»* — выполнено!\n\n🔥 Серия: *{habit.current_streak}* дней\n🏆 Рекорд: *{habit.best_streak}* дней{extra}",
            parse_mode=ParseMode.MARKDOWN
        )
        habits_all = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()
        max_streak = max([h.current_streak for h in habits_all]) if habits_all else 0
        user_db = db.query(User).filter(User.id == user.id).first()
        menu, header = get_main_menu(user_db.crystals, max_streak)
        await context.bot.send_message(
            chat_id=user.id,
            text=f"📋 *Главное меню*\n\n{header}\n\nВыбери действие 👇",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=menu
        )
    finally:
        db.close()


async def show_crystals(update: Update, context):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    db = get_db()
    try:
        user_db = db.query(User).filter(User.id == user.id).first()
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()
        max_streak = max([h.current_streak for h in habits]) if habits else 0
        progress = max_streak % 50
        filled = int(progress / 50 * 10)
        bar = "█" * filled + "░" * (10 - filled)
        crystals_icons = "💎" * user_db.crystals + "⬜" * (2 - user_db.crystals)
        message = f"""💎 *Копилка кристаллов*

У тебя: {crystals_icons} ({user_db.crystals}/2)

📖 *Как получить:*
• Каждые 50 дней серии → +1 кристалл
• Максимум 2 кристалла

🛡️ *Зачем нужны:*
• Автоматически сохраняют серию при пропуске

📊 *До следующего кристалла:*
{bar} {progress}/50 дней"""
        await query.edit_message_text(message, parse_mode=ParseMode.MARKDOWN,
                                      reply_markup=get_back_button("◀️ Назад", "settings"))
    finally:
        db.close()


async def delete_habit_start(update: Update, context):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()
        if not habits:
            await query.edit_message_text("📭 *Нет привычек для удаления*", parse_mode=ParseMode.MARKDOWN)
            return
        keyboard = []
        for habit in habits:
            keyboard.append([InlineKeyboardButton(habit.name, callback_data=f"del_{habit.id}")])
        keyboard.append([InlineKeyboardButton("◀️ Назад", callback_data="settings")])
        await query.edit_message_text("🗑 *Удаление привычки*\n\nВыбери привычку для удаления:",
                                      parse_mode=ParseMode.MARKDOWN, reply_markup=InlineKeyboardMarkup(keyboard))
    finally:
        db.close()


async def delete_habit_confirm(update: Update, context):
    query = update.callback_query
    await query.answer()
    habit_id = int(query.data.split('_')[1])
    context.user_data['delete_habit_id'] = habit_id
    await query.edit_message_text(
        "⚠️ *Точно удалить эту привычку?*\n\nВсе данные будут потеряны!",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=get_confirmation_keyboard()
    )


async def delete_habit_execute(update: Update, context):
    query = update.callback_query
    await query.answer()
    if query.data == "confirm_yes":
        habit_id = context.user_data.get('delete_habit_id')
        user = update.effective_user
        db = get_db()
        try:
            habit = db.query(Habit).filter(Habit.id == habit_id, Habit.user_id == user.id).first()
            if habit:
                habit.is_active = False
                db.commit()
                await query.edit_message_text(f"🗑 *Привычка «{habit.name}» удалена*", parse_mode=ParseMode.MARKDOWN)
        finally:
            db.close()
    else:
        await query.edit_message_text("❌ Удаление отменено")
    context.user_data.pop('delete_habit_id', None)
    await show_settings_callback(update, context)


async def show_main_menu_callback(update: Update, context):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    db = get_db()
    try:
        habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).all()
        max_streak = max([h.current_streak for h in habits]) if habits else 0
        user_db = db.query(User).filter(User.id == user.id).first()
        menu, header = get_main_menu(user_db.crystals, max_streak)
        await query.edit_message_text(
            f"📋 *Главное меню*\n\n{header}\n\nВыбери действие 👇",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=menu
        )
    finally:
        db.close()


async def cancel(update: Update, context):
    await update.message.reply_text("❌ Отменено")
    return ConversationHandler.END


# ========== ЗАПУСК БОТА ==========

def main():
    init_db()
    logger.info("База данных инициализирована")

    app = Application.builder().token(TOKEN).build()

    # Основной ConversationHandler
    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CallbackQueryHandler(add_habit_start, pattern="^add$")
        ],
        states={
            WAITING_FOR_HABIT_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_habit_name)],
            WAITING_FOR_FREQUENCY: [CallbackQueryHandler(add_habit_frequency, pattern="^freq_")],
            WAITING_FOR_CUSTOM_DAYS: [CallbackQueryHandler(add_habit_custom_days, pattern="^(day_|days_done)")],
            WAITING_FOR_TIMES_PER_WEEK: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_habit_times_per_week)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        per_message=False,
        per_chat=True
    )

    # ConversationHandler для редактирования
    edit_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(edit_habit_start, pattern="^edit_habit$")],
        states={
            WAITING_FOR_EDIT_HABIT_SELECT: [
                CallbackQueryHandler(edit_habit_select, pattern="^edit_select_"),
                CallbackQueryHandler(edit_habit_name_start, pattern="^edit_name$"),
                CallbackQueryHandler(edit_habit_frequency_start, pattern="^edit_freq$"),
                CallbackQueryHandler(edit_habit_streak_start, pattern="^edit_streak$"),
            ],
            WAITING_FOR_EDIT_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_habit_name_execute)],
            WAITING_FOR_EDIT_STREAK: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_habit_streak_execute)],
            WAITING_FOR_EDIT_FREQUENCY: [CallbackQueryHandler(edit_habit_frequency_execute, pattern="^freq_")],
            WAITING_FOR_EDIT_CUSTOM_DAYS: [CallbackQueryHandler(edit_habit_custom_days, pattern="^(day_|days_done)")],
            WAITING_FOR_EDIT_TIMES_PER_WEEK: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_habit_times_per_week)],
        },
        fallbacks=[CallbackQueryHandler(show_settings, pattern="^settings$"), CommandHandler("cancel", cancel)],
        per_message=False,
        per_chat=True
    )

    # Обработчики
    app.add_handler(conv_handler)
    app.add_handler(edit_handler)
    app.add_handler(CallbackQueryHandler(view_habits, pattern="^view$"))
    app.add_handler(CallbackQueryHandler(check_habit_start, pattern="^check$"))
    app.add_handler(CallbackQueryHandler(check_habit_execute, pattern="^check_"))
    app.add_handler(CallbackQueryHandler(delete_habit_start, pattern="^delete$"))
    app.add_handler(CallbackQueryHandler(delete_habit_confirm, pattern="^del_"))
    app.add_handler(CallbackQueryHandler(delete_habit_execute, pattern="^confirm_"))
    app.add_handler(CallbackQueryHandler(show_stats_menu, pattern="^stats_menu$"))
    app.add_handler(CallbackQueryHandler(show_heatmap, pattern="^stats_heatmap$"))
    app.add_handler(CallbackQueryHandler(show_weekday_stats, pattern="^stats_weekdays$"))
    app.add_handler(CallbackQueryHandler(show_trend_stats, pattern="^stats_trend$"))
    app.add_handler(CallbackQueryHandler(show_habit_comparison, pattern="^stats_comparison$"))
    app.add_handler(CallbackQueryHandler(show_time_heatmap, pattern="^stats_time$"))
    app.add_handler(CallbackQueryHandler(show_global_stats, pattern="^stats_global$"))
    app.add_handler(CallbackQueryHandler(back_to_stats_menu, pattern="^stats_back$"))
    app.add_handler(CallbackQueryHandler(show_crystals, pattern="^crystals$"))
    app.add_handler(CallbackQueryHandler(show_settings, pattern="^settings$"))
    app.add_handler(CallbackQueryHandler(show_main_menu_callback, pattern="^menu$"))
    app.add_handler(CommandHandler("start", start))

    # Планировщик
    moscow_tz = pytz.timezone('Europe/Moscow')
    scheduler = BackgroundScheduler()

    scheduler.add_job(
        lambda: asyncio.run_coroutine_threadsafe(check_missed_daily(app), app.loop),
        'cron',
        hour=0,
        minute=0,
        timezone=moscow_tz,
        id="check_missed"
    )

    scheduler.add_job(
        lambda: asyncio.run_coroutine_threadsafe(send_daily_reminder(app), app.loop),
        'cron',
        hour=20,
        minute=0,
        timezone=moscow_tz,
        id="daily_reminder"
    )

    scheduler.start()
    logger.info("Планировщик запущен (Москва): проверка в 00:00, напоминание в 20:00")
    logger.info("Бот запущен!")
    app.run_polling()


if __name__ == "__main__":
    main()