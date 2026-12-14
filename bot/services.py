"""Business logic for membership verification, member tag updates, and topic logging."""

from __future__ import annotations

import logging
from html import escape

from aiogram import Bot
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import User

from bot.config import Config, TEAMS_BY_KEY
from bot.database import Database
from bot.keyboards import welcome_bot_keyboard
from bot.welcome_messages import WELCOME_MESSAGES, build_welcome_text

logger = logging.getLogger(__name__)

MAX_TAG_LENGTH = 16


async def is_group_member(bot: Bot, group_id: int, user_id: int) -> bool:
    """Return True if user_id is currently a member/admin/owner of the target group."""
    try:
        member = await bot.get_chat_member(chat_id=group_id, user_id=user_id)
    except TelegramAPIError as exc:
        logger.warning("Membership check failed for user %s: %s", user_id, exc)
        return False

    if member.status in {
        ChatMemberStatus.MEMBER,
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.CREATOR,
    }:
        return True

    if member.status == ChatMemberStatus.RESTRICTED:
        return bool(getattr(member, "is_member", False))

    return False


async def send_log_to_topic(
    bot: Bot, db: Database, config: Config, text: str
) -> None:
    """Send a log message to the configured forum topic (if enabled)."""
    raw_topic = await db.get_setting("log_topic_id")
    if not raw_topic or raw_topic == "off":
        return

    try:
        topic_id = int(raw_topic)
    except ValueError:
        return

    try:
        await bot.send_message(
            chat_id=config.group_id,
            text=text,
            message_thread_id=topic_id if topic_id > 0 else None,
        )
    except TelegramAPIError as exc:
        logger.warning("Failed to send log to topic %s: %s", raw_topic, exc)


def _friendly_tag_error(exc: TelegramAPIError) -> str:
    msg = str(exc).lower()
    if "not enough rights" in msg or "can_manage_tags" in msg or "right" in msg:
        return (
            "⚠️ ربات دسترسی مدیریت تگ اعضا (Manage Tags) را در گروه ندارد. "
            "لطفاً از ادمین‌های گروه بخواهید این دسترسی را برای ربات فعال کنند."
        )
    if "administrator" in msg or "creator" in msg or "owner" in msg:
        return (
            "⚠️ بر اساس قوانین تلگرام، تگ ادمین‌ها یا مالک گروه از طریق این متد قابل تغییر نیست."
        )
    if "emoji" in msg or "tag" in msg:
        return (
            "⚠️ متن تگ نامعتبر است (حداکثر ۱۶ کاراکتر و بدون ایموجی مجاز است)."
        )
    return f"⚠️ خطا در ثبت ممبر تگ در تلگرام: {escape(str(exc))}"


async def apply_member_tag(
    bot: Bot,
    db: Database,
    config: Config,
    user_id: int,
    tag_text: str,
    team_key: str | None = None,
    actor: str = "user",
) -> tuple[bool, str]:
    """Call Telegram setChatMemberTag, persist state, and log the outcome."""
    clean_tag = tag_text.strip()
    if len(clean_tag) > MAX_TAG_LENGTH:
        return False, f"⚠️ طول تگ نمی‌تواند بیشتر از {MAX_TAG_LENGTH} کاراکتر باشد."

    try:
        await bot.set_chat_member_tag(
            chat_id=config.group_id,
            user_id=user_id,
            tag=clean_tag,
        )
    except (TelegramBadRequest, TelegramForbiddenError, TelegramAPIError) as exc:
        logger.warning(
            "set_chat_member_tag failed for user=%s tag=%r: %s",
            user_id,
            clean_tag,
            exc,
        )
        await db.add_log(
            user_id=user_id,
            action="failed",
            team=team_key or clean_tag,
            details=str(exc),
        )
        return False, _friendly_tag_error(exc)

    if clean_tag == "":
        await db.clear_tag(user_id)
        await db.add_log(
            user_id=user_id,
            action="removed",
            team=team_key,
            details=f"actor={actor}",
        )
        await send_log_to_topic(
            bot,
            db,
            config,
            f"🗑 تگ کاربر <code>{user_id}</code> حذف شد. (توسط: {escape(actor)})",
        )
        return True, ""

    await db.mark_tag_applied(user_id, team_key, clean_tag)
    action = "admin_set" if actor != "user" else "applied"
    await db.add_log(
        user_id=user_id,
        action=action,
        team=team_key or clean_tag,
        details=f"tag={clean_tag}; actor={actor}",
    )

    team_label = TEAMS_BY_KEY[team_key].label if team_key in TEAMS_BY_KEY else clean_tag
    await send_log_to_topic(
        bot,
        db,
        config,
        (
            f"🏷 ممبر تگ ثبت شد\n"
            f"• کاربر: <a href=\"tg://user?id={user_id}\">{user_id}</a>\n"
            f"• گروه: {escape(team_label)}\n"
            f"• تگ: <code>{escape(clean_tag)}</code>\n"
            f"• عامل: {escape(actor)}"
        ),
    )
    return True, ""


async def send_welcome_message(
    bot: Bot, db: Database, config: Config, user: User
) -> bool:
    """Post a non-repeating welcome message with bot CTA in the group's General topic."""
    await db.upsert_user(user.id, user.username, user.full_name)
    idx = await db.pop_next_welcome_index(len(WELCOME_MESSAGES))
    text = build_welcome_text(
        WELCOME_MESSAGES[idx],
        user.id,
        user.full_name,
        user.username,
    )

    username = ""
    try:
        me = await bot.get_me()
        username = me.username or ""
    except TelegramAPIError as exc:
        logger.warning("Could not fetch bot username for welcome button: %s", exc)

    reply_markup = welcome_bot_keyboard(username) if username else None

    try:
        # Omit message_thread_id so Telegram posts in the General topic of the forum supergroup.
        await bot.send_message(
            chat_id=config.group_id,
            text=text,
            reply_markup=reply_markup,
        )
    except TelegramAPIError as exc:
        logger.warning("Failed to send welcome message for user %s: %s", user.id, exc)
        return False

    return True
