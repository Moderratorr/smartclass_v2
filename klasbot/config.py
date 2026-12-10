"""Єдина конфігурація бота з .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


# .env у корені проєкту (батьківська папка klasbot)
BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
ENV_PATH = ROOT_DIR / ".env"

load_dotenv(ENV_PATH)


@dataclass
class BotConfig:
    token: str
    admin_id: int  # для зворотної сумісності (перший адмін)
    admin_ids: list[int]  # всі адміни (ADMIN_IDS або [ADMIN_ID])
    log_chat_id: int
    feedback_chat_id: int
    db_url: str


def get_config() -> BotConfig:
    token = os.getenv("BOT_TOKEN", "")
    admin_id = int(os.getenv("ADMIN_ID", "0"))
    log_chat_id = int(os.getenv("LOG_CHAT_ID", "0"))
    feedback_chat_id = int(os.getenv("FEEDBACK_CHAT_ID", "0"))
    db_url = os.getenv(
        "DB_URL",
        "sqlite+aiosqlite:///klasbot.db",
    )

    # ADMIN_IDS — через кому (наприклад: 123,456,789). Якщо не задано — використовуємо ADMIN_ID
    admin_ids_raw = os.getenv("ADMIN_IDS", "").strip()
    if admin_ids_raw:
        admin_ids = []
        for x in admin_ids_raw.split(","):
            try:
                tid = int(x.strip())
                if tid and tid not in admin_ids:
                    admin_ids.append(tid)
            except ValueError:
                pass
    else:
        admin_ids = [admin_id] if admin_id else []

    if not token:
        raise RuntimeError("BOT_TOKEN is not set in .env")

    return BotConfig(
        token=token,
        admin_id=admin_id,
        admin_ids=admin_ids,
        log_chat_id=log_chat_id,
        feedback_chat_id=feedback_chat_id,
        db_url=db_url,
    )
