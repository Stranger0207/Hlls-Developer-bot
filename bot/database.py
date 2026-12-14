"""Async SQLite storage for members, settings, and tag audit logs."""

from __future__ import annotations

import asyncio
import json
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """SQLite database wrapper using aiosqlite."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None
        self._welcome_lock = asyncio.Lock()

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not initialized. Call init() first.")
        return self._conn

    async def init(self) -> None:
        """Open connection, enable WAL mode, and ensure schema exists."""
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA foreign_keys=ON;")

        await self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS members (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                has_sent_message INTEGER NOT NULL DEFAULT 0,
                message_count INTEGER NOT NULL DEFAULT 0,
                last_message_at TEXT,
                last_topic_id INTEGER,
                selected_team TEXT,
                tag_applied INTEGER NOT NULL DEFAULT 0,
                tag_text TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tag_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                team TEXT,
                details TEXT,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_members_team ON members(selected_team);
            CREATE INDEX IF NOT EXISTS idx_members_pending ON members(selected_team, tag_applied);
            CREATE INDEX IF NOT EXISTS idx_tag_logs_user ON tag_logs(user_id);
            """
        )
        await self._conn.commit()

    async def close(self) -> None:
        """Close the database connection."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def upsert_user(
        self, user_id: int, username: str | None, full_name: str | None
    ) -> dict[str, Any]:
        """Insert a user if missing or update their basic profile metadata."""
        now = _utc_now()
        await self.conn.execute(
            """
            INSERT INTO members (user_id, username, full_name, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(excluded.username, members.username),
                full_name = COALESCE(excluded.full_name, members.full_name),
                updated_at = excluded.updated_at
            """,
            (user_id, username, full_name, now, now),
        )
        await self.conn.commit()
        member = await self.get_member(user_id)
        assert member is not None
        return member

    async def record_group_message(
        self,
        user_id: int,
        username: str | None,
        full_name: str | None,
        topic_id: int | None,
    ) -> dict[str, Any]:
        """Record that a user sent a message in the supergroup (and which topic)."""
        now = _utc_now()
        await self.conn.execute(
            """
            INSERT INTO members (
                user_id, username, full_name,
                has_sent_message, message_count, last_message_at, last_topic_id,
                created_at, updated_at
            )
            VALUES (?, ?, ?, 1, 1, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(excluded.username, members.username),
                full_name = COALESCE(excluded.full_name, members.full_name),
                has_sent_message = 1,
                message_count = members.message_count + 1,
                last_message_at = excluded.last_message_at,
                last_topic_id = excluded.last_topic_id,
                updated_at = excluded.updated_at
            """,
            (user_id, username, full_name, now, topic_id, now, now),
        )
        await self.conn.commit()
        member = await self.get_member(user_id)
        assert member is not None
        return member

    async def get_member(self, user_id: int) -> dict[str, Any] | None:
        """Fetch a member record by Telegram user_id."""
        cursor = await self.conn.execute(
            "SELECT * FROM members WHERE user_id = ?", (user_id,)
        )
        row = await cursor.fetchone()
        return dict(row) if row is not None else None

    async def set_selected_team(
        self,
        user_id: int,
        username: str | None,
        full_name: str | None,
        team_key: str,
    ) -> dict[str, Any]:
        """Save the team chosen by a member and reset tag_applied until applied."""
        now = _utc_now()
        await self.conn.execute(
            """
            INSERT INTO members (
                user_id, username, full_name,
                selected_team, tag_applied, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, 0, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(excluded.username, members.username),
                full_name = COALESCE(excluded.full_name, members.full_name),
                selected_team = excluded.selected_team,
                tag_applied = 0,
                updated_at = excluded.updated_at
            """,
            (user_id, username, full_name, team_key, now, now),
        )
        await self.conn.commit()
        member = await self.get_member(user_id)
        assert member is not None
        return member

    async def mark_tag_applied(
        self, user_id: int, team_key: str | None, tag_text: str
    ) -> None:
        """Mark the member's tag as applied in the group."""
        now = _utc_now()
        await self.upsert_user(user_id, None, None)
        if team_key is not None:
            await self.conn.execute(
                """
                UPDATE members
                SET selected_team = ?, tag_applied = 1, tag_text = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (team_key, tag_text, now, user_id),
            )
        else:
            await self.conn.execute(
                """
                UPDATE members
                SET tag_applied = 1, tag_text = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (tag_text, now, user_id),
            )
        await self.conn.commit()

    async def clear_tag(self, user_id: int) -> None:
        """Clear a member's team selection and applied tag."""
        now = _utc_now()
        await self.conn.execute(
            """
            UPDATE members
            SET selected_team = NULL, tag_applied = 0, tag_text = NULL, updated_at = ?
            WHERE user_id = ?
            """,
            (now, user_id),
        )
        await self.conn.commit()

    async def add_log(
        self,
        user_id: int,
        action: str,
        team: str | None = None,
        details: str | None = None,
    ) -> None:
        """Append an entry to tag_logs."""
        await self.conn.execute(
            """
            INSERT INTO tag_logs (user_id, action, team, details, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, action, team, details, _utc_now()),
        )
        await self.conn.commit()

    async def get_stats(self) -> dict[str, Any]:
        """Return aggregate counts for the admin dashboard."""
        cursor = await self.conn.execute(
            """
            SELECT
                COUNT(*) AS total_members,
                COALESCE(SUM(CASE WHEN has_sent_message = 1 THEN 1 ELSE 0 END), 0) AS messaged_members,
                COALESCE(SUM(CASE WHEN tag_applied = 1 THEN 1 ELSE 0 END), 0) AS tagged_members,
                COALESCE(SUM(CASE WHEN selected_team IS NOT NULL AND tag_applied = 0 THEN 1 ELSE 0 END), 0) AS pending_members
            FROM members
            """
        )
        summary_row = await cursor.fetchone()
        summary = dict(summary_row) if summary_row else {}

        team_cursor = await self.conn.execute(
            """
            SELECT selected_team, COUNT(*) AS cnt
            FROM members
            WHERE selected_team IS NOT NULL
            GROUP BY selected_team
            """
        )
        team_counts = {row["selected_team"]: row["cnt"] for row in await team_cursor.fetchall()}
        summary["team_counts"] = team_counts
        return summary

    async def get_members_by_team(
        self, team_key: str, limit: int = 50
    ) -> list[dict[str, Any]]:
        """List members who selected a given team."""
        cursor = await self.conn.execute(
            """
            SELECT * FROM members
            WHERE selected_team = ?
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (team_key, limit),
        )
        return [dict(row) for row in await cursor.fetchall()]

    async def get_pending_members(self, limit: int = 50) -> list[dict[str, Any]]:
        """List members who selected a team but haven't received their tag yet."""
        cursor = await self.conn.execute(
            """
            SELECT * FROM members
            WHERE selected_team IS NOT NULL AND tag_applied = 0
            ORDER BY updated_at ASC
            LIMIT ?
            """,
            (limit,),
        )
        return [dict(row) for row in await cursor.fetchall()]

    async def get_setting(self, key: str, default: str | None = None) -> str | None:
        """Read a setting value by key."""
        cursor = await self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        )
        row = await cursor.fetchone()
        return row["value"] if row is not None else default

    async def set_setting(self, key: str, value: str) -> None:
        """Create or update a setting value."""
        await self.conn.execute(
            """
            INSERT INTO settings (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        await self.conn.commit()

    async def pop_next_welcome_index(self, pool_size: int) -> int:
        """Pop the next non-repeating welcome message index from a persisted deck."""
        if pool_size < 1:
            raise ValueError("pool_size must be at least 1")

        async with self._welcome_lock:
            raw_queue = await self.get_setting("welcome_unused_indices")
            raw_last = await self.get_setting("welcome_last_index")

            last_index: int | None = None
            if raw_last is not None:
                try:
                    last_index = int(raw_last)
                except ValueError:
                    last_index = None

            queue: list[int] = []
            if raw_queue:
                try:
                    parsed = json.loads(raw_queue)
                except (ValueError, TypeError):
                    parsed = []
                if isinstance(parsed, list):
                    seen: set[int] = set()
                    for item in parsed:
                        if (
                            isinstance(item, int)
                            and not isinstance(item, bool)
                            and 0 <= item < pool_size
                            and item not in seen
                        ):
                            seen.add(item)
                            queue.append(item)

            if not queue:
                queue = list(range(pool_size))
                random.shuffle(queue)
                if pool_size > 1 and last_index is not None and queue[0] == last_index:
                    queue[0], queue[-1] = queue[-1], queue[0]

            chosen = queue.pop(0)
            await self.conn.executemany(
                """
                INSERT INTO settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                [
                    ("welcome_unused_indices", json.dumps(queue)),
                    ("welcome_last_index", str(chosen)),
                ],
            )
            await self.conn.commit()
            return chosen
