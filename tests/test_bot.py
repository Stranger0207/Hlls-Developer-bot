"""Automated tests for membership gating, pending/auto tag flow, constraints, and admin actions."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.types import CallbackQuery, Chat, Message, User

from bot.config import Config, TEAMS, TEAMS_BY_KEY
from bot.database import Database
from bot.handlers.group import create_group_router
from bot.handlers.user import (
    NOT_MEMBER_TEXT,
    handle_private_start,
    handle_team_selection,
)
from bot.services import MAX_TAG_LENGTH, apply_member_tag


def _make_user(user_id: int, username: str = "dev", full_name: str = "Dev User") -> User:
    return User(id=user_id, is_bot=False, first_name=full_name, username=username)


def _make_private_message(user: User, text: str = "/start") -> AsyncMock:
    msg = AsyncMock(spec=Message)
    msg.from_user = user
    msg.chat = Chat(id=user.id, type=ChatType.PRIVATE)
    msg.text = text
    msg.answer = AsyncMock()
    return msg


def _make_callback(user: User, data: str) -> AsyncMock:
    cb = AsyncMock(spec=CallbackQuery)
    cb.from_user = user
    cb.data = data
    cb.message = _make_private_message(user)
    cb.answer = AsyncMock()
    return cb


@pytest_asyncio.fixture
async def db(tmp_path):
    database = Database(str(tmp_path / "test_hdc.db"))
    await database.init()
    yield database
    await database.close()


@pytest.fixture
def config() -> Config:
    return Config(
        bot_token="123456:TEST",
        group_id=-1001234567890,
        admin_ids=frozenset({900001, 900002}),
        db_path=":memory:",
    )


def test_all_team_tags_follow_telegram_constraints():
    assert len(TEAMS) == 8
    for team in TEAMS:
        assert 1 <= len(team.tag) <= MAX_TAG_LENGTH
        assert team.tag.isascii()


@pytest.mark.asyncio
async def test_non_member_is_blocked_with_exact_message(db: Database, config: Config):
    bot = AsyncMock()
    bot.get_chat_member = AsyncMock(
        return_value=SimpleNamespace(status=ChatMemberStatus.LEFT)
    )
    user = _make_user(111111)
    msg = _make_private_message(user)

    await handle_private_start(msg, bot, db, config)

    msg.answer.assert_awaited_once()
    sent_text = msg.answer.call_args.args[0]
    assert sent_text == NOT_MEMBER_TEXT


@pytest.mark.asyncio
async def test_member_without_group_message_is_queued_then_auto_tagged_in_topic(
    db: Database, config: Config
):
    bot = AsyncMock()
    bot.get_chat_member = AsyncMock(
        return_value=SimpleNamespace(status=ChatMemberStatus.MEMBER)
    )
    bot.set_chat_member_tag = AsyncMock(return_value=True)
    bot.send_message = AsyncMock()

    user = _make_user(222222, username="ali", full_name="Ali")
    cb = _make_callback(user, "team:prime")

    # 1. Member selects Prime before sending any group message
    await handle_team_selection(cb, bot, db, config)

    bot.set_chat_member_tag.assert_not_awaited()
    reply_text = cb.message.answer.call_args.args[0]
    assert "تاییده" in reply_text
    assert "یک پیام توی گروه ارسال کنید" in reply_text

    stored = await db.get_member(user.id)
    assert stored is not None
    assert stored["selected_team"] == "prime"
    assert stored["tag_applied"] == 0
    assert stored["has_sent_message"] == 0

    # 2. Simulate member sending a message inside a forum topic (thread 42)
    group_router = create_group_router(config.group_id)
    group_handler = group_router.message.handlers[-1].callback

    group_msg = AsyncMock(spec=Message)
    group_msg.from_user = user
    group_msg.chat = Chat(id=config.group_id, type=ChatType.SUPERGROUP, is_forum=True)
    group_msg.message_thread_id = 42
    group_msg.text = "سلام بچه‌ها"
    group_msg.caption = None
    group_msg.photo = None
    group_msg.video = None
    group_msg.document = None
    group_msg.audio = None
    group_msg.voice = None
    group_msg.sticker = None
    group_msg.animation = None
    group_msg.video_note = None
    group_msg.poll = None
    group_msg.location = None
    group_msg.contact = None

    await group_handler(group_msg, bot, db, config)

    bot.set_chat_member_tag.assert_awaited_once_with(
        chat_id=config.group_id,
        user_id=user.id,
        tag=TEAMS_BY_KEY["prime"].tag,
    )
    bot.send_message.assert_awaited_once()
    dm_text = bot.send_message.call_args.kwargs["text"]
    assert "ثبت و تایید شد" in dm_text

    updated = await db.get_member(user.id)
    assert updated is not None
    assert updated["has_sent_message"] == 1
    assert updated["last_topic_id"] == 42
    assert updated["tag_applied"] == 1
    assert updated["tag_text"] == "Prime"


@pytest.mark.asyncio
async def test_member_who_already_messaged_gets_tagged_immediately(
    db: Database, config: Config
):
    bot = AsyncMock()
    bot.get_chat_member = AsyncMock(
        return_value=SimpleNamespace(status=ChatMemberStatus.MEMBER)
    )
    bot.set_chat_member_tag = AsyncMock(return_value=True)

    user = _make_user(333333, username="sara", full_name="Sara")
    await db.record_group_message(user.id, user.username, user.full_name, topic_id=7)

    cb = _make_callback(user, "team:davinci")
    await handle_team_selection(cb, bot, db, config)

    bot.set_chat_member_tag.assert_awaited_once_with(
        chat_id=config.group_id,
        user_id=user.id,
        tag="Davinci",
    )
    reply_text = cb.message.answer.call_args.args[0]
    assert "ثبت و تایید شد" in reply_text

    updated = await db.get_member(user.id)
    assert updated is not None
    assert updated["tag_applied"] == 1
    assert updated["tag_text"] == "Davinci"


@pytest.mark.asyncio
async def test_admin_stats_pending_and_tag_removal(db: Database, config: Config):
    bot = AsyncMock()
    bot.set_chat_member_tag = AsyncMock(return_value=True)

    await db.set_selected_team(444444, "u1", "User 1", "vanguard")
    await db.record_group_message(555555, "u2", "User 2", topic_id=10)
    await apply_member_tag(
        bot=bot,
        db=db,
        config=config,
        user_id=555555,
        tag_text="Legacy",
        team_key="legacy",
        actor="admin:900001",
    )

    stats = await db.get_stats()
    assert stats["total_members"] == 2
    assert stats["messaged_members"] == 1
    assert stats["tagged_members"] == 1
    assert stats["pending_members"] == 1

    pending = await db.get_pending_members()
    assert len(pending) == 1
    assert pending[0]["user_id"] == 444444

    # Remove tag via empty string
    ok, err = await apply_member_tag(
        bot=bot,
        db=db,
        config=config,
        user_id=555555,
        tag_text="",
        team_key=None,
        actor="admin:900001",
    )
    assert ok is True
    assert err == ""
    bot.set_chat_member_tag.assert_awaited_with(
        chat_id=config.group_id,
        user_id=555555,
        tag="",
    )
    cleared = await db.get_member(555555)
    assert cleared is not None
    assert cleared["tag_applied"] == 0
    assert cleared["selected_team"] is None
