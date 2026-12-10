from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from ..config import get_config


class Role:
    ADMIN = "admin"
    STUDENT = "student"


class AuthMiddleware(BaseMiddleware):
    """Simple role middleware based on user ID.

    - ADMIN_ID from .env -> role "admin"
    - everyone else -> role "student"
    """

    def __init__(self) -> None:
        super().__init__()
        cfg = get_config()
        self.admin_ids: set[int] = set(cfg.admin_ids)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        from_user = getattr(event, "from_user", None) or data.get("event_from_user")
        if from_user is None and hasattr(event, "message") and event.message is not None:
            from_user = getattr(event.message, "from_user", None)
        if from_user is None and hasattr(event, "callback_query") and event.callback_query is not None:
            from_user = getattr(event.callback_query, "from_user", None)
        if from_user is None and hasattr(event, "edited_message") and event.edited_message is not None:
            from_user = getattr(event.edited_message, "from_user", None)
        role = Role.STUDENT

        if from_user and from_user.id in self.admin_ids:
            role = Role.ADMIN

        data["role"] = role
        data["is_admin"] = role == Role.ADMIN

        return await handler(event, data)

