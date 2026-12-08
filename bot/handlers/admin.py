"""Admin panel handlers (private chat, restricted to configured admin IDs)."""

from __future__ import annotations

from html import escape

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.config import Config, TEAMS, TEAMS_BY_KEY
from bot.database import Database
from bot.keyboards import (
    admin_back_keyboard,
    admin_main_keyboard,
    admin_manual_target_keyboard,
    admin_pending_keyboard,
    admin_teams_keyboard,
)
from bot.services import MAX_TAG_LENGTH, apply_member_tag


class AdminStates(StatesGroup):
    waiting_manual_user_id = State()
    waiting_custom_tag = State()
    waiting_log_topic_id = State()
    waiting_invite_link = State()
    waiting_broadcast_topic = State()
    waiting_broadcast_text = State()


class IsAdminFilter(BaseFilter):
    """Allow updates only from users listed in ADMIN_IDS."""

    def __init__(self, admin_ids: frozenset[int]) -> None:
        self.admin_ids = admin_ids

    async def __call__(self, event: Message | CallbackQuery) -> bool:
        user = event.from_user
        return user is not None and user.id in self.admin_ids


async def _admin_home_text(db: Database, config: Config) -> tuple[str, bool]:
    allow_change = (await db.get_setting("allow_tag_change", "1")) == "1"
    log_topic = await db.get_setting("log_topic_id", "off")
    invite_link = await db.get_setting("group_invite_link")
    if invite_link is None:
        invite_link = config.group_invite_link or "تنظیم نشده"
    elif invite_link == "":
        invite_link = "تنظیم نشده"

    text = (
        "🛠 <b>پنل مدیریت ربات Hills Developer Community</b>\n\n"
        f"• شناسه گروه: <code>{config.group_id}</code>\n"
        f"• تاپیک لاگ: <code>{escape(str(log_topic))}</code>\n"
        f"• تغییر گروه توسط کاربر: {'آزاد 🔓' if allow_change else 'قفل 🔒'}\n"
        f"• لینک دعوت: <code>{escape(invite_link)}</code>\n\n"
        "گزینه مورد نظر را انتخاب کنید:"
    )
    return text, allow_change


def create_admin_router(admin_ids: frozenset[int]) -> Router:
    """Create the admin panel router restricted to configured admin IDs."""
    router = Router(name="admin")
    admin_filter = IsAdminFilter(admin_ids)

    router.message.filter(F.chat.type == ChatType.PRIVATE, admin_filter)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE, admin_filter)

    @router.message(Command("admin"))
    async def cmd_admin(
        message: Message, state: FSMContext, db: Database, config: Config
    ) -> None:
        await state.clear()
        text, allow_change = await _admin_home_text(db, config)
        await message.answer(
            text, reply_markup=admin_main_keyboard(allow_change)
        )

    @router.callback_query(F.data == "admin:home")
    async def cb_admin_home(
        callback: CallbackQuery, state: FSMContext, db: Database, config: Config
    ) -> None:
        await state.clear()
        text, allow_change = await _admin_home_text(db, config)
        if callback.message is not None:
            await callback.message.edit_text(
                text, reply_markup=admin_main_keyboard(allow_change)
            )
        await callback.answer()

    @router.callback_query(F.data == "admin:stats")
    async def cb_admin_stats(callback: CallbackQuery, db: Database) -> None:
        stats = await db.get_stats()
        team_counts = stats.get("team_counts", {})
        lines = [
            "📊 <b>آمار کلی ربات</b>",
            "",
            f"• کل کاربران ثبت‌شده: <b>{stats.get('total_members', 0)}</b>",
            f"• کاربران دارای پیام در گروه: <b>{stats.get('messaged_members', 0)}</b>",
            f"• تگ‌های ثبت‌شده: <b>{stats.get('tagged_members', 0)}</b>",
            f"• در صف انتظار پیام: <b>{stats.get('pending_members', 0)}</b>",
            "",
            "<b>تفکیک گروه‌ها:</b>",
        ]
        for team in TEAMS:
            cnt = team_counts.get(team.key, 0)
            lines.append(f"• {team.label}: <b>{cnt}</b>")

        if callback.message is not None:
            await callback.message.edit_text(
                "\n".join(lines), reply_markup=admin_back_keyboard()
            )
        await callback.answer()

    @router.callback_query(F.data == "admin:teams")
    async def cb_admin_teams(callback: CallbackQuery) -> None:
        if callback.message is not None:
            await callback.message.edit_text(
                "👥 یکی از گروه‌ها را برای مشاهده اعضا انتخاب کنید:",
                reply_markup=admin_teams_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data.startswith("admin:team:"))
    async def cb_admin_team_members(
        callback: CallbackQuery, db: Database
    ) -> None:
        team_key = callback.data.split(":", 2)[2] if callback.data else ""
        team = TEAMS_BY_KEY.get(team_key)
        if team is None:
            await callback.answer("گروه نامعتبر است.", show_alert=True)
            return

        members = await db.get_members_by_team(team_key, limit=40)
        lines = [f"👥 <b>اعضای گروه {team.label}</b> ({len(members)} مورد اخیر)", ""]
        if not members:
            lines.append("هنوز عضوی برای این گروه ثبت نشده است.")
        else:
            for idx, m in enumerate(members, start=1):
                status_icon = "✅" if m.get("tag_applied") else "⏳"
                name = escape(m.get("full_name") or "بدون‌نام")
                uname = f"@{escape(m['username'])}" if m.get("username") else "-"
                lines.append(
                    f"{idx}. {status_icon} {name} ({uname}) | <code>{m['user_id']}</code>"
                )

        if callback.message is not None:
            await callback.message.edit_text(
                "\n".join(lines), reply_markup=admin_teams_keyboard()
            )
        await callback.answer()

    @router.callback_query(F.data == "admin:pending")
    async def cb_admin_pending(callback: CallbackQuery, db: Database) -> None:
        pending = await db.get_pending_members(limit=30)
        lines = [f"⏳ <b>صف انتظار دریافت تگ</b> ({len(pending)} نفر)", ""]
        if not pending:
            lines.append("در حال حاضر کاربری در صف انتظار نیست.")
        else:
            for idx, m in enumerate(pending, start=1):
                name = escape(m.get("full_name") or "بدون‌نام")
                team_key = m.get("selected_team") or "-"
                team_label = (
                    TEAMS_BY_KEY[team_key].label
                    if team_key in TEAMS_BY_KEY
                    else team_key
                )
                lines.append(
                    f"{idx}. {name} | <code>{m['user_id']}</code> → {escape(team_label)}"
                )

        if callback.message is not None:
            await callback.message.edit_text(
                "\n".join(lines), reply_markup=admin_pending_keyboard(pending)
            )
        await callback.answer()

    @router.callback_query(F.data.startswith("admin:force_apply:"))
    async def cb_admin_force_apply(
        callback: CallbackQuery, bot: Bot, db: Database, config: Config
    ) -> None:
        raw_uid = callback.data.split(":", 2)[2] if callback.data else ""
        try:
            target_uid = int(raw_uid)
        except ValueError:
            await callback.answer("شناسه نامعتبر است.", show_alert=True)
            return

        member = await db.get_member(target_uid)
        if member is None or not member.get("selected_team"):
            await callback.answer("اطلاعات انتظار یافت نشد.", show_alert=True)
            return

        team_key = member["selected_team"]
        team = TEAMS_BY_KEY.get(team_key)
        if team is None:
            await callback.answer("گروه نامعتبر است.", show_alert=True)
            return

        ok, err = await apply_member_tag(
            bot=bot,
            db=db,
            config=config,
            user_id=target_uid,
            tag_text=team.tag,
            team_key=team.key,
            actor=f"admin:{callback.from_user.id}",
        )
        if not ok:
            await callback.answer(err[:180], show_alert=True)
            return

        await callback.answer("✅ تگ با موفقیت اعمال شد!", show_alert=True)
        await cb_admin_pending(callback, db)

    @router.callback_query(F.data == "admin:manual_tag")
    async def cb_admin_manual_tag(
        callback: CallbackQuery, state: FSMContext
    ) -> None:
        await state.set_state(AdminStates.waiting_manual_user_id)
        if callback.message is not None:
            await callback.message.edit_text(
                "🏷 آیدی عددی کاربر (<code>user_id</code>) را ارسال کنید:",
                reply_markup=admin_back_keyboard(),
            )
        await callback.answer()

    @router.message(AdminStates.waiting_manual_user_id)
    async def handle_manual_user_id(
        message: Message, state: FSMContext
    ) -> None:
        raw = (message.text or "").strip()
        try:
            target_uid = int(raw)
        except ValueError:
            await message.answer("❌ لطفاً یک آیدی عددی معتبر ارسال کنید.")
            return

        await state.clear()
        await message.answer(
            f"عملیات برای کاربر <code>{target_uid}</code> را انتخاب کنید:",
            reply_markup=admin_manual_target_keyboard(target_uid),
        )

    @router.callback_query(F.data.startswith("admin:setteam:"))
    async def cb_admin_set_team(
        callback: CallbackQuery, bot: Bot, db: Database, config: Config
    ) -> None:
        parts = (callback.data or "").split(":")
        if len(parts) != 4:
            await callback.answer("داده نامعتبر است.", show_alert=True)
            return
        target_uid = int(parts[2])
        team = TEAMS_BY_KEY.get(parts[3])
        if team is None:
            await callback.answer("گروه نامعتبر است.", show_alert=True)
            return

        ok, err = await apply_member_tag(
            bot=bot,
            db=db,
            config=config,
            user_id=target_uid,
            tag_text=team.tag,
            team_key=team.key,
            actor=f"admin:{callback.from_user.id}",
        )
        if ok:
            await callback.answer(f"✅ تگ {team.tag} ثبت شد.", show_alert=True)
        else:
            await callback.answer(err[:180], show_alert=True)

    @router.callback_query(F.data.startswith("admin:removetag:"))
    async def cb_admin_remove_tag(
        callback: CallbackQuery, bot: Bot, db: Database, config: Config
    ) -> None:
        target_uid = int((callback.data or "").split(":")[2])
        ok, err = await apply_member_tag(
            bot=bot,
            db=db,
            config=config,
            user_id=target_uid,
            tag_text="",
            team_key=None,
            actor=f"admin:{callback.from_user.id}",
        )
        if ok:
            await callback.answer("🗑 تگ کاربر حذف شد.", show_alert=True)
        else:
            await callback.answer(err[:180], show_alert=True)

    @router.callback_query(F.data.startswith("admin:customtag:"))
    async def cb_admin_custom_tag(
        callback: CallbackQuery, state: FSMContext
    ) -> None:
        target_uid = int((callback.data or "").split(":")[2])
        await state.set_state(AdminStates.waiting_custom_tag)
        await state.update_data(target_user_id=target_uid)
        if callback.message is not None:
            await callback.message.edit_text(
                f"✏️ متن تگ دلخواه برای <code>{target_uid}</code> را بفرستید "
                f"(حداکثر {MAX_TAG_LENGTH} کاراکتر، بدون ایموجی):",
                reply_markup=admin_back_keyboard(),
            )
        await callback.answer()

    @router.message(AdminStates.waiting_custom_tag)
    async def handle_custom_tag_text(
        message: Message,
        state: FSMContext,
        bot: Bot,
        db: Database,
        config: Config,
    ) -> None:
        data = await state.get_data()
        target_uid = int(data["target_user_id"])
        tag_text = (message.text or "").strip()

        ok, err = await apply_member_tag(
            bot=bot,
            db=db,
            config=config,
            user_id=target_uid,
            tag_text=tag_text,
            team_key=None,
            actor=f"admin:{message.from_user.id}",
        )
        await state.clear()
        if ok:
            await message.answer(
                f"✅ تگ <code>{escape(tag_text)}</code> برای کاربر <code>{target_uid}</code> ثبت شد.",
                reply_markup=admin_back_keyboard(),
            )
        else:
            await message.answer(err, reply_markup=admin_back_keyboard())

    @router.callback_query(F.data == "admin:log_topic")
    async def cb_admin_log_topic(
        callback: CallbackQuery, state: FSMContext
    ) -> None:
        await state.set_state(AdminStates.waiting_log_topic_id)
        if callback.message is not None:
            await callback.message.edit_text(
                "📌 آیدی عددی تاپیک لاگ را بفرستید:\n"
                "• عدد <code>0</code> برای تاپیک General\n"
                "• عبارت <code>off</code> برای غیرفعال کردن لاگ\n"
                "• یا دستور <code>/setlogtopic</code> را مستقیم داخل همان تاپیک در گروه ارسال کنید.",
                reply_markup=admin_back_keyboard(),
            )
        await callback.answer()

    @router.message(AdminStates.waiting_log_topic_id)
    async def handle_log_topic_input(
        message: Message, state: FSMContext, db: Database
    ) -> None:
        val = (message.text or "").strip().lower()
        if val != "off":
            try:
                int(val)
            except ValueError:
                await message.answer("❌ لطفاً عدد معتبر، 0 یا off ارسال کنید.")
                return

        await db.set_setting("log_topic_id", val)
        await state.clear()
        await message.answer(
            f"✅ تنظیم تاپیک لاگ ذخیره شد: <code>{escape(val)}</code>",
            reply_markup=admin_back_keyboard(),
        )

    @router.callback_query(F.data == "admin:invite_link")
    async def cb_admin_invite_link(
        callback: CallbackQuery, state: FSMContext
    ) -> None:
        await state.set_state(AdminStates.waiting_invite_link)
        if callback.message is not None:
            await callback.message.edit_text(
                "🔗 لینک دعوت گروه را ارسال کنید (یا برای حذف عبارت <code>clear</code> را بفرستید):",
                reply_markup=admin_back_keyboard(),
            )
        await callback.answer()

    @router.message(AdminStates.waiting_invite_link)
    async def handle_invite_link_input(
        message: Message, state: FSMContext, db: Database
    ) -> None:
        val = (message.text or "").strip()
        if val.lower() == "clear":
            await db.set_setting("group_invite_link", "")
            msg = "🗑 لینک دعوت پاک شد."
        else:
            await db.set_setting("group_invite_link", val)
            msg = f"✅ لینک دعوت ذخیره شد:\n<code>{escape(val)}</code>"

        await state.clear()
        await message.answer(msg, reply_markup=admin_back_keyboard())

    @router.callback_query(F.data == "admin:toggle_change")
    async def cb_admin_toggle_change(
        callback: CallbackQuery, db: Database, config: Config
    ) -> None:
        current = await db.get_setting("allow_tag_change", "1")
        new_val = "0" if current == "1" else "1"
        await db.set_setting("allow_tag_change", new_val)

        text, allow_change = await _admin_home_text(db, config)
        if callback.message is not None:
            await callback.message.edit_text(
                text, reply_markup=admin_main_keyboard(allow_change)
            )
        await callback.answer(
            "🔓 تغییر گروه آزاد شد." if new_val == "1" else "🔒 تغییر گروه قفل شد."
        )

    @router.callback_query(F.data == "admin:broadcast")
    async def cb_admin_broadcast(
        callback: CallbackQuery, state: FSMContext
    ) -> None:
        await state.set_state(AdminStates.waiting_broadcast_topic)
        if callback.message is not None:
            await callback.message.edit_text(
                "📢 آیدی تاپیک مقصد را ارسال کنید (عدد <code>0</code> برای General):",
                reply_markup=admin_back_keyboard(),
            )
        await callback.answer()

    @router.message(AdminStates.waiting_broadcast_topic)
    async def handle_broadcast_topic(
        message: Message, state: FSMContext
    ) -> None:
        raw = (message.text or "").strip()
        try:
            topic_id = int(raw)
        except ValueError:
            await message.answer("❌ لطفاً آیدی عددی تاپیک (یا 0) را ارسال کنید.")
            return

        await state.update_data(broadcast_topic_id=topic_id)
        await state.set_state(AdminStates.waiting_broadcast_text)
        await message.answer(
            "📝 حالا متن پیام ارسالی به تاپیک را بفرستید:",
            reply_markup=admin_back_keyboard(),
        )

    @router.message(AdminStates.waiting_broadcast_text)
    async def handle_broadcast_text(
        message: Message, state: FSMContext, bot: Bot, config: Config
    ) -> None:
        data = await state.get_data()
        topic_id = int(data["broadcast_topic_id"])
        text = message.text or ""
        if not text.strip():
            await message.answer("❌ متن پیام نمی‌تواند خالی باشد.")
            return

        try:
            await bot.send_message(
                chat_id=config.group_id,
                text=text,
                message_thread_id=topic_id if topic_id > 0 else None,
            )
        except TelegramAPIError as exc:
            await state.clear()
            await message.answer(
                f"⚠️ ارسال پیام به تاپیک ناموفق بود: <code>{escape(str(exc))}</code>",
                reply_markup=admin_back_keyboard(),
            )
            return

        await state.clear()
        await message.answer(
            f"✅ پیام با موفقیت به تاپیک <code>{topic_id}</code> ارسال شد.",
            reply_markup=admin_back_keyboard(),
        )

    return router
