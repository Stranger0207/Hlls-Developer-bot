"""Inline keyboards for member flows, group prompts, and the admin panel."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.config import TEAMS


def teams_keyboard() -> InlineKeyboardMarkup:
    """8 community sub-group buttons arranged in 2 columns x 4 rows."""
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(TEAMS), 2):
        row = [
            InlineKeyboardButton(
                text=team.label,
                callback_data=f"team:{team.key}",
            )
            for team in TEAMS[i : i + 2]
        ]
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def not_member_keyboard(invite_link: str | None = None) -> InlineKeyboardMarkup:
    """Keyboard shown to users who are not yet members of the target group."""
    rows: list[list[InlineKeyboardButton]] = []
    if invite_link:
        rows.append(
            [
                InlineKeyboardButton(
                    text="عضویت در گروه Hills Developer Community",
                    url=invite_link,
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="بررسی مجدد عضویت 🔄",
                callback_data="check_membership",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def group_start_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    """Deep-link button posted in group topics so members can start the bot."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="دریافت ممبر تگ 🏷",
                    url=f"https://t.me/{bot_username}?start=group",
                )
            ]
        ]
    )


def welcome_bot_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    """Deep-link button posted beneath welcome messages in the General topic."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="ورود به ربات 🤖",
                    url=f"https://t.me/{bot_username}?start=welcome",
                )
            ]
        ]
    )


def admin_main_keyboard(allow_change: bool) -> InlineKeyboardMarkup:
    """Main admin control panel keyboard."""
    change_label = (
        "🔓 تغییر گروه: آزاد" if allow_change else "🔒 تغییر گروه: قفل"
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 آمار کلی", callback_data="admin:stats"),
                InlineKeyboardButton(
                    text="👥 اعضا بر اساس گروه", callback_data="admin:teams"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⏳ صف انتظار تگ", callback_data="admin:pending"
                ),
                InlineKeyboardButton(
                    text="🏷 تنظیم/حذف دستی تگ", callback_data="admin:manual_tag"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📌 تنظیم تاپیک لاگ", callback_data="admin:log_topic"
                ),
                InlineKeyboardButton(
                    text="📢 ارسال پیام به تاپیک", callback_data="admin:broadcast"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🔗 تنظیم لینک دعوت", callback_data="admin:invite_link"
                ),
                InlineKeyboardButton(
                    text=change_label, callback_data="admin:toggle_change"
                ),
            ],
        ]
    )


def admin_back_keyboard() -> InlineKeyboardMarkup:
    """Single button to return to the admin main menu."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔙 بازگشت به پنل", callback_data="admin:home")]
        ]
    )


def admin_teams_keyboard() -> InlineKeyboardMarkup:
    """Team selector for inspecting members per team."""
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(TEAMS), 2):
        row = [
            InlineKeyboardButton(
                text=team.label,
                callback_data=f"admin:team:{team.key}",
            )
            for team in TEAMS[i : i + 2]
        ]
        rows.append(row)
    rows.append(
        [InlineKeyboardButton(text="🔙 بازگشت به پنل", callback_data="admin:home")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_pending_keyboard(pending_members: list[dict]) -> InlineKeyboardMarkup:
    """Buttons to force-apply pending tags for queued members."""
    rows: list[list[InlineKeyboardButton]] = []
    for member in pending_members[:10]:
        uid = member["user_id"]
        name = member.get("full_name") or member.get("username") or str(uid)
        team_key = member.get("selected_team") or "?"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"⚡ اعمال تگ {name[:20]} ({team_key})",
                    callback_data=f"admin:force_apply:{uid}",
                )
            ]
        )
    rows.append(
        [InlineKeyboardButton(text="🔙 بازگشت به پنل", callback_data="admin:home")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_manual_target_keyboard(target_user_id: int) -> InlineKeyboardMarkup:
    """Keyboard for manually assigning a team, custom tag, or removing a user's tag."""
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(TEAMS), 2):
        row = [
            InlineKeyboardButton(
                text=team.label,
                callback_data=f"admin:setteam:{target_user_id}:{team.key}",
            )
            for team in TEAMS[i : i + 2]
        ]
        rows.append(row)
    rows.append(
        [
            InlineKeyboardButton(
                text="✏️ تگ دلخواه",
                callback_data=f"admin:customtag:{target_user_id}",
            ),
            InlineKeyboardButton(
                text="🗑 حذف تگ",
                callback_data=f"admin:removetag:{target_user_id}",
            ),
        ]
    )
    rows.append(
        [InlineKeyboardButton(text="🔙 بازگشت به پنل", callback_data="admin:home")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)
