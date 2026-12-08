"""Private-chat handlers for member verification and team tag selection."""

from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, Message

from bot.config import Config, TEAMS_BY_KEY
from bot.database import Database
from bot.keyboards import not_member_keyboard, teams_keyboard
from bot.services import apply_member_tag, is_group_member

NOT_MEMBER_TEXT = (
    "برای استفاده از ربات در گروه Hills Developer Community عضو باشید!"
)
WELCOME_TEXT = (
    "وقت بخیر دوست برنامه نویسم، لطفا گروهی که داخل هیلز توش هستی رو انتخاب کن"
)
TAG_CHANGE_LOCKED_TEXT = (
    "🔒 تغییر گروه در حال حاضر توسط ادمین‌ها قفل شده است. "
    "در صورت نیاز با ادمین‌های گروه هماهنگ کنید."
)

router = Router(name="user")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


async def _get_invite_link(db: Database, config: Config) -> str | None:
    link = await db.get_setting("group_invite_link")
    if link is not None:
        return link or None
    return config.group_invite_link or None


@router.message(CommandStart())
async def handle_private_start(
    message: Message, bot: Bot, db: Database, config: Config
) -> None:
    """Greet verified group members and present the 8 Hills team buttons."""
    user = message.from_user
    if user is None:
        return

    is_member = await is_group_member(bot, config.group_id, user.id)
    if not is_member:
        invite_link = await _get_invite_link(db, config)
        await message.answer(
            NOT_MEMBER_TEXT,
            reply_markup=not_member_keyboard(invite_link),
        )
        return

    await db.upsert_user(user.id, user.username, user.full_name)
    await message.answer(WELCOME_TEXT, reply_markup=teams_keyboard())


@router.callback_query(F.data == "check_membership")
async def handle_check_membership(
    callback: CallbackQuery, bot: Bot, db: Database, config: Config
) -> None:
    """Re-check group membership when the user clicks the refresh button."""
    user = callback.from_user
    is_member = await is_group_member(bot, config.group_id, user.id)
    if not is_member:
        await callback.answer(NOT_MEMBER_TEXT, show_alert=True)
        return

    await db.upsert_user(user.id, user.username, user.full_name)
    if callback.message is not None:
        try:
            await callback.message.edit_text(
                WELCOME_TEXT, reply_markup=teams_keyboard()
            )
        except TelegramAPIError:
            await callback.message.answer(
                WELCOME_TEXT, reply_markup=teams_keyboard()
            )
    await callback.answer("✅ عضویت شما تایید شد!")


@router.callback_query(F.data.startswith("team:"))
async def handle_team_selection(
    callback: CallbackQuery, bot: Bot, db: Database, config: Config
) -> None:
    """Save chosen team and either apply the tag immediately or wait for a group message."""
    user = callback.from_user
    team_key = callback.data.split(":", 1)[1] if callback.data else ""
    team = TEAMS_BY_KEY.get(team_key)
    if team is None:
        await callback.answer("❌ گروه انتخاب‌شده معتبر نیست.", show_alert=True)
        return

    is_member = await is_group_member(bot, config.group_id, user.id)
    if not is_member:
        invite_link = await _get_invite_link(db, config)
        if callback.message is not None:
            await callback.message.answer(
                NOT_MEMBER_TEXT,
                reply_markup=not_member_keyboard(invite_link),
            )
        await callback.answer(NOT_MEMBER_TEXT, show_alert=True)
        return

    existing = await db.get_member(user.id)
    allow_change = (await db.get_setting("allow_tag_change", "1")) == "1"
    if (
        existing is not None
        and existing.get("tag_applied") == 1
        and existing.get("selected_team") != team.key
        and not allow_change
    ):
        await callback.answer(TAG_CHANGE_LOCKED_TEXT, show_alert=True)
        return

    member = await db.set_selected_team(
        user.id, user.username, user.full_name, team.key
    )

    if not member["has_sent_message"]:
        await db.add_log(
            user_id=user.id,
            action="pending",
            team=team.key,
            details="awaiting_first_group_message",
        )
        pending_text = (
            f"✅ تاییده! گروه {team.label} برات ثبت شد.\n"
            "فقط کافیه یک پیام توی گروه ارسال کنید تا ممبر تگ رو دریافت کنید!"
        )
        if callback.message is not None:
            await callback.message.answer(pending_text)
        await callback.answer("ثبت شد؛ منتظر اولین پیام شما در گروه")
        return

    ok, error_msg = await apply_member_tag(
        bot=bot,
        db=db,
        config=config,
        user_id=user.id,
        tag_text=team.tag,
        team_key=team.key,
        actor="user",
    )
    if ok:
        success_text = (
            f"✅ ثبت و تایید شد! گروه {team.label} با موفقیت روی ممبر تگت در گروه ثبت شد."
        )
        if callback.message is not None:
            await callback.message.answer(success_text)
        await callback.answer("✅ ممبر تگ ثبت شد!")
    else:
        if callback.message is not None:
            await callback.message.answer(error_msg)
        await callback.answer("خطا در ثبت ممبر تگ", show_alert=True)
