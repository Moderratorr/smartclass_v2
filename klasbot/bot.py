import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat
from aiogram.client.default import DefaultBotProperties

from aiogram.exceptions import TelegramNetworkError
from .config import get_config
from .database.crud import (
    async_session_factory,
    db_keepalive,
    get_top_users_by_month_points,
    get_top_user_by_week_points,
    init_db,
)
from .handlers import admin, common, student
from .middlewares.auth import AuthMiddleware
from .middlewares.db import DbSessionMiddleware

# Назви місяців українською для звіту
MONTH_NAMES_UK = (
    "Січень", "Лютий", "Березень", "Квітень", "Травень", "Червень",
    "Липень", "Серпень", "Вересень", "Жовтень", "Листопад", "Грудень",
)


BOT_LOCK_PATH = Path(__file__).resolve().parents[1] / ".bot.lock"


def acquire_bot_lock() -> bool:
    """Заборонити запуск другої копії бота одночасно."""
    try:
        fd = os.open(BOT_LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        with os.fdopen(fd, "w", encoding="utf-8") as lock_file:
            lock_file.write(str(os.getpid()))
        return True
    except FileExistsError:
        return False


def release_bot_lock() -> None:
    try:
        BOT_LOCK_PATH.unlink(missing_ok=True)
    except OSError:
        pass


def _last_monthly_report_path() -> Path:
    return Path(__file__).resolve().parents[1] / ".last_monthly_report.json"


async def _db_keepalive_task() -> None:
    """Кожні 5 хв виконує легкий запит до БД, щоб з'єднання залишались активними після простою."""
    while True:
        try:
            await asyncio.sleep(300)  # 5 хвилин
        except asyncio.CancelledError:
            return
        try:
            await db_keepalive()
        except Exception as e:
            logging.warning("DB keepalive: %s", e)


async def _send_monthly_report_task(bot: Bot) -> None:
    """Раз на добу перевіряє: якщо сьогодні 1-ше число — надсилає підсумок за попередній місяць у лог-чат."""
    config = get_config()
    report_path = _last_monthly_report_path()

    while True:
        try:
            await asyncio.sleep(3600)  # перевірка кожну годину
        except asyncio.CancelledError:
            return

        now = datetime.now(timezone.utc)
        if now.day != 1:
            continue

        prev_year = now.year if now.month > 1 else now.year - 1
        prev_month = now.month - 1 or 12

        last_sent = None
        if report_path.exists():
            try:
                last_sent = json.loads(report_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        if last_sent and last_sent.get("year") == prev_year and last_sent.get("month") == prev_month:
            continue

        try:
            async with async_session_factory() as session:
                rows = await get_top_users_by_month_points(session, prev_year, prev_month, limit=5)
        except Exception as e:
            logging.error("Monthly report: failed to get data: %s", e)
            continue

        month_label = f"{MONTH_NAMES_UK[prev_month - 1]} {prev_year}"
        top_parts = []
        for user, points in rows:
            pts = round(float(points))
            top_parts.append(f"👤 {user.last_name} {user.first_name} — {pts} ⭐")
        top_line = " ".join(top_parts) if top_parts else "немає даних"
        text = f"#Місяць_завершено 👤 {month_label} | Топ-5: {top_line}"

        if not config.log_chat_id:
            logging.warning("LOG_CHAT_ID не задано — місячний звіт не надіслано.")
            continue
        try:
            await bot.send_message(chat_id=config.log_chat_id, text=text)
        except Exception as e:
            logging.error("Monthly report: failed to send: %s", e)
            continue

        try:
            report_path.write_text(
                json.dumps({"year": prev_year, "month": prev_month}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as e:
            logging.warning("Не вдалось зберегти last_monthly_report: %s", e)


def _last_student_of_week_path() -> Path:
    return Path(__file__).resolve().parents[1] / ".last_student_of_week.json"


async def _send_student_of_week_task(bot: Bot) -> None:
    """Раз на тиждень (понеділок): надсилає в лог-чат «Учень тижня» — хто набрав найбільше очок за останні 7 днів."""
    config = get_config()
    report_path = _last_student_of_week_path()

    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            return

        now = datetime.now(timezone.utc)
        if now.weekday() != 0:
            continue

        last_sent = None
        if report_path.exists():
            try:
                last_sent = json.loads(report_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        week_key = now.strftime("%Y-%W")
        if last_sent and last_sent.get("week") == week_key:
            continue

        try:
            async with async_session_factory() as session:
                row = await get_top_user_by_week_points(session, days=7)
        except Exception as e:
            logging.error("Student of week: failed to get data: %s", e)
            continue

        if not row:
            continue
        user, points = row
        text = (
            f"🌟 <b>Учень тижня</b> 🌟\n"
            f"За останні 7 днів найбільше очок набрав(ла):\n"
            f"👤 <b>{user.last_name} {user.first_name}</b> — {points:.0f} ⭐"
        )
        if not config.log_chat_id:
            logging.warning("LOG_CHAT_ID не задано — «Учень тижня» не надіслано.")
            continue
        try:
            await bot.send_message(chat_id=config.log_chat_id, text=text)
        except Exception as e:
            logging.error("Student of week: failed to send: %s", e)
            continue
        try:
            report_path.write_text(
                json.dumps({"week": week_key}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as e:
            logging.warning("Не вдалось зберегти last_student_of_week: %s", e)


async def set_bot_commands(bot: Bot, config=None) -> None:
    commands = [
        BotCommand(command="start", description="Почати роботу з КласБот"),
        BotCommand(command="menu", description="Відкрити головне меню"),
        BotCommand(command="help", description="Пояснення, як працює КласБот"),
        BotCommand(command="info", description="Опис адмін-команд (для вчителя)"),
        BotCommand(command="admin", description="Адмін-меню (для вчителя)"),
        BotCommand(command="cancel", description="Скасувати поточну дію"),
        BotCommand(command="user_history", description="Історія транзакцій учня (для вчителя)"),
        BotCommand(command="reset_progress", description="Скинути золото, очки, історію та статистику"),
        BotCommand(command="reply", description="Відповісти учню"),
        BotCommand(command="sms", description="Прямий чат з учнем за прізвищем"),
        BotCommand(command="close_sms", description="Закрити прямий чат з учнем"),
        BotCommand(command="backup", description="Резервна копія бази (для вчителя)"),
    ]
    await bot.set_my_commands(commands)
    
    # Вимкнути меню команд у чаті взаємозв'язку
    if config and config.feedback_chat_id:
        await bot.set_my_commands(
            commands=[],
            scope=BotCommandScopeChat(chat_id=config.feedback_chat_id),
        )


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    if not acquire_bot_lock():
        logging.error("Бот вже запущений у іншому процесі. Зупиняю новий екземпляр.")
        return

    try:
        config = get_config()

        # Init DB (create tables)
        await init_db()

        bot = Bot(token=config.token, default=DefaultBotProperties(parse_mode="HTML"))
        storage = MemoryStorage()
        dp = Dispatcher(storage=storage)

        # Middlewares
        dp.update.outer_middleware(DbSessionMiddleware(async_session_factory))
        dp.update.middleware(AuthMiddleware())

        # Routers
        dp.include_routers(
            common.router,
            student.router,
            admin.router,
        )

        try:
            await set_bot_commands(bot, config)
        except TelegramNetworkError as e:
            logging.warning("Не вдалося встановити команди бота: %s", e)

        logging.info("КласБот запущено.")

        report_task = asyncio.create_task(_send_monthly_report_task(bot))
        student_of_week_task = asyncio.create_task(_send_student_of_week_task(bot))
        keepalive_task = asyncio.create_task(_db_keepalive_task())
        try:
            await dp.start_polling(bot)
        finally:
            report_task.cancel()
            student_of_week_task.cancel()
            keepalive_task.cancel()
            try:
                await report_task
            except asyncio.CancelledError:
                pass
            try:
                await student_of_week_task
            except asyncio.CancelledError:
                pass
            try:
                await keepalive_task
            except asyncio.CancelledError:
                pass
    finally:
        release_bot_lock()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logging.info("КласБот зупинено.")

