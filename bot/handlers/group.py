"""Forum supergroup handlers: topic tracking, automatic pending tag application, and shortcuts."""

from __future__ import annotations

import logging
import time

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import ChatMemberUpdatedFilter, Command, IS_MEMBER, IS_NOT_MEMBER
from aiogram.types import ChatMemberUpdated, Message

from bot.config import Config, TEAMS_BY_KEY
from bot.database import Database
from bot.keyboards import group_start_keyboard
from bot.services import apply_member_tag, send_welcome_message

logger = logging.getLogger(__name__)

WELCOME_DEDUP_TTL_SECONDS = 60.0


def _has_real_content(message: Message) -> bool:
    """Exclude pure service updates (joins, leaves, forum topic created, etc.)."""
    return any(
        (
            message.text,
            message.caption,
            message.photo,
            message.video,
            message.document,
            message.audio,
            message.voice,
            message.sticker,
            message.animation,
            message.video_note,
            message.poll,
            message.location,
            message.contact,
        )
    )


def create_group_router(group_id: int) -> Router:
    """Create a router bound strictly to the configured forum supergroup."""
    router = Router(name="group")
    router.message.filter(F.chat.id == group_id)
    router.chat_member.filter(F.chat.id == group_id)

    recent_welcomes: dict[int, float] = {}

    def _claim_welcome_slot(user_id: int) -> bool:
        """Atomically claim a short-lived dedup slot across join update paths."""
        now = time.monotonic()
        expired = [
            uid
            for uid, ts in recent_welcomes.items()
            if now - ts > WELCOME_DEDUP_TTL_SECONDS
        ]
        for uid in expired:
            recent_welcomes.pop(uid, None)
        if user_id in recent_welcomes:
            return False
        recent_welcomes[user_id] = now
        return True

    @router.message(Command("setlogtopic"))
    async def handle_set_log_topic(
        message: Message, db: Database, config: Config
    ) -> None:
        """Bind the current forum topic as the bot's log channel (admins only)."""
        user = message.from_user
        if user is None or user.id not in config.admin_ids:
            return

        topic_id = message.message_thread_id or 0
        await db.set_setting("log_topic_id", str(topic_id))
        await message.reply(
            f"✅ این تاپیک (<code>{topic_id}</code>) به عنوان تاپیک لاگ ربات تنظیم شد."
        )

    @router.message(Command("start", "tag"))
    async def handle_group_start_or_tag(message: Message, bot: Bot) -> None:
        """Reply in the same topic with a deep-link button to start the bot in DM."""
        me = await bot.get_me()
        username = me.username or ""
        if not username:
            await message.reply("برای انتخاب گروه و دریافت ممبر تگ، ربات را در پیوی استارت کنید.")
            return

        await message.reply(
            "سلام! برای انتخاب گروهت در Hills Developer Community و دریافت ممبر تگ، روی دکمه زیر بزن 👇",
            reply_markup=group_start_keyboard(username),
        )

    @router.message(F.new_chat_members)
    async def handle_new_chat_members(
        message: Message, bot: Bot, db: Database, config: Config
    ) -> None:
        """Delete Telegram's join service message and welcome newcomers in General."""
        try:
            await message.delete()
        except TelegramAPIError as exc:
            logger.warning(
                "Could not delete join message %s: %s", message.message_id, exc
            )

        for member in message.new_chat_members or ():
            if member.is_bot or not _claim_welcome_slot(member.id):
                continue
            await send_welcome_message(bot=bot, db=db, config=config, user=member)

    @router.chat_member(ChatMemberUpdatedFilter(IS_NOT_MEMBER >> IS_MEMBER))
    async def handle_chat_member_joined(
        event: ChatMemberUpdated, bot: Bot, db: Database, config: Config
    ) -> None:
        """Fallback welcome when Telegram suppresses new_chat_members service messages."""
        member = event.new_chat_member.user
        if member.is_bot or not _claim_welcome_slot(member.id):
            return
        await send_welcome_message(bot=bot, db=db, config=config, user=member)

    @router.message()
    async def handle_group_message(
        message: Message, bot: Bot, db: Database, config: Config
    ) -> None:
        """Record member activity in any topic and apply any pending member tag."""
        user = message.from_user
        if user is None or user.is_bot:
            return

        if not _has_real_content(message):
            return

        member = await db.record_group_message(
            user_id=user.id,
            username=user.username,
            full_name=user.full_name,
            topic_id=message.message_thread_id,
        )

        team_key = member.get("selected_team")
        if not team_key or member.get("tag_applied"):
            return

        team = TEAMS_BY_KEY.get(team_key)
        if team is None:
            return

        ok, _ = await apply_member_tag(
            bot=bot,
            db=db,
            config=config,
            user_id=user.id,
            tag_text=team.tag,
            team_key=team.key,
            actor="auto_on_message",
        )
        if ok:
            try:
                await bot.send_message(
                    chat_id=user.id,
                    text=(
                        f"✅ ثبت و تایید شد! گروه {team.label} "
                        "با موفقیت روی ممبر تگت در گروه ثبت شد."
                    ),
                )
            except TelegramAPIError as exc:
                logger.debug("Could not DM user %s after auto-tag: %s", user.id, exc)

    return router
