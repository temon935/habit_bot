import asyncio
from telegram import Bot
from config import TOKEN

async def get_effects():
    bot = Bot(token=TOKEN)
    try:
        # Пытаемся получить список эффектов
        effects = await bot.get_available_message_effects()
        if effects:
            print("✅ Доступные эффекты:")
            for effect in effects[:10]:  # Покажем первые 10
                print(f"  Название: {effect.name}")
                print(f"  ID: {effect.id}")
                print(f"  Эмодзи: {effect.emoji}")
                print("-" * 40)
        else:
            print("❌ Нет доступных эффектов или API не поддерживается")
    except Exception as e:
        print(f"❌ Ошибка: {e}")
        print("Возможно, API эффектов недоступен в вашем регионе")

asyncio.run(get_effects())