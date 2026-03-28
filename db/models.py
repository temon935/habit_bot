from sqlalchemy import Column, Integer, String, DateTime, Boolean, ForeignKey, Date, Text
from sqlalchemy.orm import relationship
from datetime import datetime
from db.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)  # Telegram user_id
    username = Column(String(100), nullable=True)
    first_name = Column(String(100))
    registered_at = Column(DateTime, default=datetime.now)
    crystals = Column(Integer, default=0)  # Количество кристаллов (0-2)
    last_crystal_earned = Column(DateTime, nullable=True)

    # Relationships
    habits = relationship("Habit", back_populates="user", cascade="all, delete-orphan")


class Habit(Base):
    __tablename__ = "habits"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    name = Column(String(200))
    frequency_type = Column(String(50), default="daily")  # daily, weekdays, weekends, custom_days, times_per_week
    custom_days = Column(String(200), nullable=True)  # JSON с днями недели
    times_per_week = Column(Integer, default=7)  # Количество раз в неделю
    current_streak = Column(Integer, default=0)
    best_streak = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.now)
    is_active = Column(Boolean, default=True)

    # Relationships
    user = relationship("User", back_populates="habits")
    logs = relationship("HabitLog", back_populates="habit", cascade="all, delete-orphan")


class HabitLog(Base):
    __tablename__ = "habit_logs"

    id = Column(Integer, primary_key=True)
    habit_id = Column(Integer, ForeignKey("habits.id"))
    date = Column(Date, default=datetime.now().date)
    created_at = Column(DateTime, default=datetime.now)

    # Relationships
    habit = relationship("Habit", back_populates="logs")