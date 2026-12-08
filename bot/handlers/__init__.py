"""Router registration package."""

from bot.handlers.admin import create_admin_router
from bot.handlers.group import create_group_router
from bot.handlers.user import router as user_router

__all__ = ["create_admin_router", "create_group_router", "user_router"]
