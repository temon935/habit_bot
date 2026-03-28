from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton

def get_main_menu():
    """Главное меню"""
    keyboard = [
        [InlineKeyboardButton("📊 Мои привычки", callback_data="view_habits")],
        [InlineKeyboardButton("✅ Отметить выполнение", callback_data="check_habit")],
        [InlineKeyboardButton("➕ Добавить привычку", callback_data="add_habit")],
        [InlineKeyboardButton("✏️ Редактировать привычку", callback_data="edit_habits")],
        [InlineKeyboardButton("🗑 Удалить привычку", callback_data="delete_habit")],
        [InlineKeyboardButton("📈 Моя статистика", callback_data="my_stats")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_back_button():
    """Кнопка назад"""
    keyboard = [[InlineKeyboardButton("↩️ Назад в меню", callback_data="back_to_menu")]]
    return InlineKeyboardMarkup(keyboard)

def get_confirmation_keyboard():
    """Клавиатура подтверждения"""
    keyboard = [
        [
            InlineKeyboardButton("✅ Да", callback_data="confirm_yes"),
            InlineKeyboardButton("❌ Нет", callback_data="confirm_no")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_edit_menu():
    """Меню редактирования"""
    keyboard = [
        [InlineKeyboardButton("📝 Изменить название", callback_data="edit_name")],
        [InlineKeyboardButton("🎯 Изменить цель", callback_data="edit_target")],
        [InlineKeyboardButton("↩️ Назад", callback_data="back_to_menu")]
    ]
    return InlineKeyboardMarkup(keyboard)

def get_target_keyboard():
    """Клавиатура выбора цели"""
    buttons = []
    for i in range(1, 8):
        buttons.append([InlineKeyboardButton(f"{i} день", callback_data=f"target_{i}")])
    buttons.append([InlineKeyboardButton("↩️ Назад", callback_data="back_to_menu")])
    return InlineKeyboardMarkup(buttons)
