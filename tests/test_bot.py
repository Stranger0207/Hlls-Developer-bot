"""Automated tests for membership gating, pending/auto tag flow, constraints, and admin actions."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Chat, ChatMemberUpdated, Message, User

from bot.config import Config, TEAMS, TEAMS_BY_KEY
from bot.database import Database
from bot.handlers.group import create_group_router
from bot.handlers.user import (
    NOT_MEMBER_TEXT,
    handle_private_start,
    handle_team_selection,
)
from bot.services import MAX_TAG_LENGTH, apply_member_tag
from bot.welcome_messages import (
    WELCOME_MESSAGES,
    WELCOME_TAG_CTA,
    build_welcome_text,
)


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


def test_welcome_messages_pool_has_100_unique_valid_entries():
    assert len(WELCOME_MESSAGES) == 100
    assert len(set(WELCOME_MESSAGES)) == 100
    for idx, template in enumerate(WELCOME_MESSAGES):
        assert template.count("{mention}") == 1, f"Template {idx} missing {{mention}}"
        assert "<" not in template and ">" not in template, (
            f"Template {idx} contains raw HTML brackets"
        )
        rendered = build_welcome_text(template, 123456, "Ali <Dev>", "alidev")
        assert '<a href="tg://user?id=123456">Ali &lt;Dev&gt;</a>' in rendered
        assert rendered.endswith(WELCOME_TAG_CTA)


@pytest.mark.asyncio
async def test_pop_next_welcome_index_no_repeats_and_persists_across_restart(tmp_path):
    db_file = str(tmp_path / "welcome_deck.db")
    db1 = Database(db_file)
    await db1.init()
    first_batch = [await db1.pop_next_welcome_index(100) for _ in range(40)]
    await db1.close()

    db2 = Database(db_file)
    await db2.init()
    second_batch = [await db2.pop_next_welcome_index(100) for _ in range(60)]
    hundredth_index = second_batch[-1]
    next_cycle_first = await db2.pop_next_welcome_index(100)
    await db2.close()

    all_hundred = first_batch + second_batch
    assert len(all_hundred) == 100
    assert set(all_hundred) == set(range(100))
    assert 0 <= next_cycle_first < 100
    assert next_cycle_first != hundredth_index


def _get_group_join_handlers(group_id: int):
    router = create_group_router(group_id)
    new_members_handler = next(
        h.callback
        for h in router.message.handlers
        if h.callback.__name__ == "handle_new_chat_members"
    )
    chat_member_handler = next(
        h.callback
        for h in router.chat_member.handlers
        if h.callback.__name__ == "handle_chat_member_joined"
    )
    return new_members_handler, chat_member_handler


def _make_join_message(group_id: int, members: list[User], message_id: int = 1001) -> AsyncMock:
    msg = AsyncMock(spec=Message)
    msg.message_id = message_id
    msg.chat = Chat(id=group_id, type=ChatType.SUPERGROUP, is_forum=True)
    msg.new_chat_members = members
    msg.delete = AsyncMock()
    return msg


def _make_chat_member_event(group_id: int, user: User) -> AsyncMock:
    event = AsyncMock(spec=ChatMemberUpdated)
    event.chat = Chat(id=group_id, type=ChatType.SUPERGROUP, is_forum=True)
    event.new_chat_member = SimpleNamespace(user=user, status=ChatMemberStatus.MEMBER)
    return event


@pytest.mark.asyncio
async def test_new_chat_members_deletes_join_message_and_welcomes_in_general(
    db: Database, config: Config
):
    bot = AsyncMock()
    bot.get_me = AsyncMock(return_value=SimpleNamespace(username="hdc_tag_bot"))
    bot.send_message = AsyncMock()

    new_members_handler, _ = _get_group_join_handlers(config.group_id)
    newcomer = _make_user(777001, username="reza_dev", full_name="Reza")
    join_msg = _make_join_message(config.group_id, [newcomer])

    await new_members_handler(join_msg, bot, db, config)

    join_msg.delete.assert_awaited_once()
    bot.send_message.assert_awaited_once()
    kwargs = bot.send_message.call_args.kwargs
    assert kwargs["chat_id"] == config.group_id
    assert kwargs.get("message_thread_id") is None
    assert '<a href="tg://user?id=777001">Reza</a>' in kwargs["text"]
    assert WELCOME_TAG_CTA in kwargs["text"]

    markup = kwargs["reply_markup"]
    assert markup is not None
    btn = markup.inline_keyboard[0][0]
    assert btn.text == "ورود به ربات 🤖"
    assert btn.url == "https://t.me/hdc_tag_bot?start=welcome"


@pytest.mark.asyncio
async def test_join_deduplication_between_message_and_chat_member(
    db: Database, config: Config
):
    bot = AsyncMock()
    bot.get_me = AsyncMock(return_value=SimpleNamespace(username="hdc_tag_bot"))
    bot.send_message = AsyncMock()

    # Case 1: new_chat_members arrives first, then chat_member
    new_members_handler, chat_member_handler = _get_group_join_handlers(config.group_id)
    user1 = _make_user(888001, username="nima", full_name="Nima")
    join_msg1 = _make_join_message(config.group_id, [user1], message_id=2001)
    cm_event1 = _make_chat_member_event(config.group_id, user1)

    await new_members_handler(join_msg1, bot, db, config)
    await chat_member_handler(cm_event1, bot, db, config)

    join_msg1.delete.assert_awaited_once()
    bot.send_message.assert_awaited_once()

    # Case 2: chat_member arrives first, then new_chat_members (still deletes join msg!)
    bot.send_message.reset_mock()
    user2 = _make_user(888002, username="mina", full_name="Mina")
    join_msg2 = _make_join_message(config.group_id, [user2], message_id=2002)
    cm_event2 = _make_chat_member_event(config.group_id, user2)

    await chat_member_handler(cm_event2, bot, db, config)
    await new_members_handler(join_msg2, bot, db, config)

    join_msg2.delete.assert_awaited_once()
    bot.send_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_join_handles_delete_error_and_ignores_bots(
    db: Database, config: Config
):
    bot = AsyncMock()
    bot.get_me = AsyncMock(return_value=SimpleNamespace(username="hdc_tag_bot"))
    bot.send_message = AsyncMock()

    new_members_handler, chat_member_handler = _get_group_join_handlers(config.group_id)
    human = _make_user(999001, username="parham", full_name="Parham")
    other_bot = User(id=999002, is_bot=True, first_name="HelperBot", username="helper_bot")

    join_msg = _make_join_message(config.group_id, [other_bot, human])
    join_msg.delete = AsyncMock(
        side_effect=TelegramBadRequest(method=AsyncMock(), message="message can't be deleted")
    )

    await new_members_handler(join_msg, bot, db, config)

    join_msg.delete.assert_awaited_once()
    bot.send_message.assert_awaited_once()
    assert "999001" in bot.send_message.call_args.kwargs["text"]

    # Bot joining via chat_member is also ignored
    bot.send_message.reset_mock()
    await chat_member_handler(_make_chat_member_event(config.group_id, other_bot), bot, db, config)
    bot.send_message.assert_not_awaited()
