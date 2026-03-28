#!/usr/bin/env python
import logging
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ConversationHandler
from config import TOKEN
from bot.handlers import HabitBotHandlers
from bot.states import States
from db.database import init_db

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

def main():
    """Запуск бота"""
    # Инициализация базы данных
    init_db()
    logger.info("База данных инициализирована")

    # Создаем экземпляр Application
    application = Application.builder().token(TOKEN).build()

    # Создаем обработчики
    handlers = HabitBotHandlers()

    # Регистрируем команды
    application.add_handler(CommandHandler("start", handlers.start))
    application.add_handler(CommandHandler("menu", handlers.menu))

    # ConversationHandler для добавления первой привычки
    conv_handler_first_habit = ConversationHandler(
        entry_points=[CommandHandler("start", handlers.start)],
        states={
            States.WAITING_FOR_FIRST_HABIT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.add_habit_name)
            ],
        },
        fallbacks=[CommandHandler("cancel", handlers.cancel)],
        name="first_habit_conversation",
        persistent=False
    )

    # ConversationHandler для добавления привычки
    conv_handler_add_habit = ConversationHandler(
        entry_points=[CallbackQueryHandler(handlers.add_habit_start, pattern="^add_habit$")],
        states={
            States.WAITING_FOR_HABIT_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.add_habit_name)
            ],
            States.WAITING_FOR_HABIT_TARGET: [
                CallbackQueryHandler(handlers.add_habit_target, pattern="^target_")
            ],
        },
        fallbacks=[CallbackQueryHandler(handlers.menu, pattern="^back_to_menu$"), CommandHandler("cancel", handlers.cancel)],
        name="add_habit_conversation",
        persistent=False
    )

    # ConversationHandler для отметки привычки
    conv_handler_check_habit = ConversationHandler(
        entry_points=[CallbackQueryHandler(handlers.check_habit_start, pattern="^check_habit$")],
        states={
            States.SELECTING_HABIT_TO_CHECK: [
                CallbackQueryHandler(handlers.check_habit_execute, pattern="^check_")
            ],
        },
        fallbacks=[CallbackQueryHandler(handlers.menu, pattern="^back_to_menu$")],
        name="check_habit_conversation",
        persistent=False
    )

    # ConversationHandler для редактирования привычки
    conv_handler_edit_habit = ConversationHandler(
        entry_points=[CallbackQueryHandler(handlers.edit_habits_start, pattern="^edit_habits$")],
        states={
            States.SELECTING_HABIT_TO_EDIT: [
                CallbackQueryHandler(handlers.edit_habit_menu, pattern="^edit_select_"),
                CallbackQueryHandler(handlers.edit_habit_name_start, pattern="^edit_name$"),
                CallbackQueryHandler(handlers.edit_habit_target_start, pattern="^edit_target$"),
            ],
            States.WAITING_FOR_EDIT_HABIT_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.edit_habit_name_execute)
            ],
            States.WAITING_FOR_EDIT_TARGET: [
                CallbackQueryHandler(handlers.edit_habit_target_execute, pattern="^target_")
            ],
        },
        fallbacks=[CallbackQueryHandler(handlers.menu, pattern="^back_to_menu$"), CommandHandler("cancel", handlers.cancel)],
        name="edit_habit_conversation",
        persistent=False
    )

    # ConversationHandler для удаления привычки
    conv_handler_delete_habit = ConversationHandler(
        entry_points=[CallbackQueryHandler(handlers.delete_habit_start, pattern="^delete_habit$")],
        states={
            States.SELECTING_HABIT_TO_DELETE: [
                CallbackQueryHandler(handlers.delete_habit_confirm, pattern="^delete_select_")
            ],
            States.CONFIRM_DELETE: [
                CallbackQueryHandler(handlers.delete_habit_execute, pattern="^(confirm_yes|confirm_no)$")
            ],
        },
        fallbacks=[CallbackQueryHandler(handlers.menu, pattern="^back_to_menu$")],
        name="delete_habit_conversation",
        persistent=False
    )

    # Обработчики кнопок меню
    application.add_handler(CallbackQueryHandler(handlers.view_habits, pattern="^view_habits$"))
    application.add_handler(CallbackQueryHandler(handlers.my_stats, pattern="^my_stats$"))
    application.add_handler(CallbackQueryHandler(handlers.menu, pattern="^back_to_menu$"))

    # Добавляем все обработчики
    application.add_handler(conv_handler_first_habit)
    application.add_handler(conv_handler_add_habit)
    application.add_handler(conv_handler_check_habit)
    application.add_handler(conv_handler_edit_habit)
    application.add_handler(conv_handler_delete_habit)

    # Запускаем бота
    logger.info("Бот запущен")
    application.run_polling()

if __name__ == '__main__':
    main()
