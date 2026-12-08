"""Configuration and team definitions for the HDC Member Tag Bot."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Team:
    """Represents a Hills Developer Community sub-group."""

    key: str
    label: str
    tag: str


TEAMS: tuple[Team, ...] = (
    Team(key="prime", label="Prime💥", tag="Prime"),
    Team(key="davinci", label="Davinci 👨🏻🎨", tag="Davinci"),
    Team(key="infinity", label="Infinity ♾️", tag="Infinity"),
    Team(key="dynasty", label="Dynasty 🏛", tag="Dynasty"),
    Team(key="vanguard", label="Vanguard 🛡", tag="Vanguard"),
    Team(key="legacy", label="Legacy 🔥", tag="Legacy"),
    Team(key="aventra", label="Aventra 🧭", tag="Aventra"),
    Team(key="vision", label="Vision 👁", tag="Vision"),
)

TEAMS_BY_KEY: dict[str, Team] = {team.key: team for team in TEAMS}

DEFAULT_DB_PATH = "data/hdc_bot.db"


@dataclass(frozen=True)
class Config:
    """Runtime configuration loaded from environment variables."""

    bot_token: str
    group_id: int
    admin_ids: frozenset[int] = frozenset()
    db_path: str = DEFAULT_DB_PATH
    group_invite_link: str = ""


def _parse_admin_ids(raw: str | None) -> frozenset[int]:
    if not raw or not raw.strip():
        return frozenset()
    ids: set[int] = set()
    for part in raw.split(","):
        item = part.strip()
        if item:
            ids.add(int(item))
    return frozenset(ids)


def load_config(require_token: bool = True) -> Config:
    """Load configuration from `.env` and process environment variables."""
    load_dotenv()

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if require_token and not bot_token:
        raise ValueError("BOT_TOKEN environment variable is required.")

    raw_group_id = os.getenv("GROUP_ID", "").strip()
    if not raw_group_id:
        raise ValueError("GROUP_ID environment variable is required.")
    group_id = int(raw_group_id)

    admin_ids = _parse_admin_ids(os.getenv("ADMIN_IDS"))
    db_path = os.getenv("DB_PATH", DEFAULT_DB_PATH).strip() or DEFAULT_DB_PATH
    group_invite_link = os.getenv("GROUP_INVITE_LINK", "").strip()

    return Config(
        bot_token=bot_token,
        group_id=group_id,
        admin_ids=admin_ids,
        db_path=db_path,
        group_invite_link=group_invite_link,
    )
