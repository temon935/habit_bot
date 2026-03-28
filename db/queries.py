from sqlalchemy.orm import Session
from datetime import datetime, date, timedelta
from typing import List, Optional, Dict
from db.models import User, Habit, HabitLog, Achievement, UserAchievement

class UserQueries:
    """Запросы для пользователей"""
    
    @staticmethod
    def get_or_create_user(db: Session, user_id: int, username: str = None, first_name: str = None) -> User:
        """Получить или создать пользователя"""
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            user = User(
                id=user_id,
                username=username,
                first_name=first_name
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        return user
    
    @staticmethod
    def get_user_habits(db: Session, user_id: int, active_only: bool = True) -> List[Habit]:
        """Получить привычки пользователя"""
        query = db.query(Habit).filter(Habit.user_id == user_id)
        if active_only:
            query = query.filter(Habit.is_active == True)
        return query.all()
    
    @staticmethod
    def get_habit_by_id(db: Session, habit_id: int, user_id: int) -> Optional[Habit]:
        """Получить привычку по ID"""
        return db.query(Habit).filter(Habit.id == habit_id, Habit.user_id == user_id).first()

class HabitQueries:
    """Запросы для привычек"""
    
    @staticmethod
    def create_habit(db: Session, user_id: int, name: str, target_days: int = 7) -> Habit:
        """Создать привычку"""
        habit = Habit(
            user_id=user_id,
            name=name,
            target_days=target_days
        )
        db.add(habit)
        db.commit()
        db.refresh(habit)
        return habit
    
    @staticmethod
    def update_habit_name(db: Session, habit_id: int, new_name: str) -> bool:
        """Обновить название привычки"""
        habit = db.query(Habit).filter(Habit.id == habit_id).first()
        if habit:
            habit.name = new_name
            db.commit()
            return True
        return False
    
    @staticmethod
    def update_habit_target(db: Session, habit_id: int, new_target: int) -> bool:
        """Обновить цель привычки"""
        habit = db.query(Habit).filter(Habit.id == habit_id).first()
        if habit:
            habit.target_days = new_target
            db.commit()
            return True
        return False
    
    @staticmethod
    def delete_habit(db: Session, habit_id: int, soft_delete: bool = True) -> bool:
        """Удалить привычку (soft delete)"""
        habit = db.query(Habit).filter(Habit.id == habit_id).first()
        if habit:
            if soft_delete:
                habit.is_active = False
            else:
                db.delete(habit)
            db.commit()
            return True
        return False

class HabitLogQueries:
    """Запросы для отметок привычек"""
    
    @staticmethod
    def check_habit_today(db: Session, habit_id: int, check_date: date = None) -> bool:
        """Проверить, выполнена ли привычка сегодня"""
        if check_date is None:
            check_date = date.today()
        log = db.query(HabitLog).filter(
            HabitLog.habit_id == habit_id,
            HabitLog.date == check_date
        ).first()
        return log is not None
    
    @staticmethod
    def mark_habit(db: Session, habit_id: int, mark_date: date = None) -> HabitLog:
        """Отметить выполнение привычки"""
        if mark_date is None:
            mark_date = date.today()
        
        # Проверяем, не отмечали ли уже
        if HabitLogQueries.check_habit_today(db, habit_id, mark_date):
            return None
        
        log = HabitLog(habit_id=habit_id, date=mark_date)
        db.add(log)
        db.commit()
        db.refresh(log)
        
        # Обновляем стрики
        HabitLogQueries.update_streaks(db, habit_id)
        
        return log
    
    @staticmethod
    def update_streaks(db: Session, habit_id: int):
        """Обновить стрики привычки"""
        habit = db.query(Habit).filter(Habit.id == habit_id).first()
        if not habit:
            return
        
        # Получаем все отметки в хронологическом порядке
        logs = db.query(HabitLog).filter(HabitLog.habit_id == habit_id).order_by(HabitLog.date).all()
        
        if not logs:
            habit.current_streak = 0
            db.commit()
            return
        
        # Вычисляем текущий стрик
        today = date.today()
        current_streak = 0
        check_date = today
        
        while True:
            has_log = any(log.date == check_date for log in logs)
            if has_log:
                current_streak += 1
                check_date -= timedelta(days=1)
            else:
                break
        
        habit.current_streak = current_streak
        
        # Обновляем лучший стрик
        if current_streak > habit.best_streak:
            habit.best_streak = current_streak
        
        db.commit()
    
    @staticmethod
    def get_habit_stats(db: Session, habit_id: int) -> Dict:
        """Получить статистику по привычке"""
        logs = db.query(HabitLog).filter(HabitLog.habit_id == habit_id).all()
        total_completions = len(logs)
        
        # Подсчет выполненных дней за последние 30 дней
        thirty_days_ago = date.today() - timedelta(days=30)
        last_30_days = sum(1 for log in logs if log.date >= thirty_days_ago)
        
        return {
            "total_completions": total_completions,
            "last_30_days": last_30_days,
            "completion_rate": (last_30_days / 30 * 100) if last_30_days < 30 else 100
        }
