from datetime import datetime, timedelta
from typing import Dict, List
from db.models import Habit, HabitLog

def format_habit_message(habit: Habit, is_completed_today: bool = None) -> str:
    """Форматирование сообщения для привычки"""
    if is_completed_today is None:
        is_completed_today = False
    
    status = "✅ Выполнено сегодня" if is_completed_today else "⭕️ Еще не выполнено"
    
    message = f"""
🔹 *{habit.name}*

📅 Текущий стрик: {habit.current_streak} {'дней' if habit.current_streak != 1 else 'день'}
🏆 Лучший стрик: {habit.best_streak} {'дней' if habit.best_streak != 1 else 'день'}
🎯 Цель: {habit.target_days} дней в неделе
{status}
"""
    return message

def get_motivational_message(streak: int) -> str:
    """Получить мотивационное сообщение на основе стрика"""
    if streak == 1:
        return "🔥 Отличный старт! Продолжай в том же духе!"
    elif streak == 3:
        return "🎉 3 дня подряд! Ты делаешь это привычкой!"
    elif streak == 7:
        return "🏆 Целая неделя! Ты невероятен!"
    elif streak == 14:
        return "⚡️ Две недели! Твоя дисциплина впечатляет!"
    elif streak == 30:
        return "💎 МЕСЯЦ! Ты настоящий герой! Продолжай в том же духе!"
    elif streak == 100:
        return "👑 100 ДНЕЙ! Ты легенда! Так держать!"
    else:
        return "💪 Отлично! Продолжай держать ритм!"

def check_achievements(db, user_id: int) -> List[str]:
    """Проверить и выдать новые достижения"""
    # TODO: Реализовать проверку достижений
    return []
