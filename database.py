"""
Persistent storage for the bot, backed by SQLite (via aiosqlite).

All tables are created on first run. A single shared connection is opened
in bot.py and passed around via `bot.db`.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Optional

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    host TEXT NOT NULL,                -- Java IP (also used for Bedrock if bedrock_host is unset)
    bedrock_host TEXT,                 -- Bedrock IP, only needed when it differs from `host`
    port INTEGER,                      -- Bedrock port, if the user supplied one (else default 19132)
    status_channel_id INTEGER,
    status_message_id INTEGER,
    members_channel_id INTEGER,
    language TEXT NOT NULL DEFAULT 'en',
    last_online INTEGER NOT NULL DEFAULT 0,
    last_players TEXT NOT NULL DEFAULT '[]',   -- JSON list of player names
    created_by INTEGER,
    UNIQUE(guild_id, name)
);

CREATE TABLE IF NOT EXISTS notify_subscriptions (
    server_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    PRIMARY KEY (server_id, user_id),
    FOREIGN KEY (server_id) REFERENCES servers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS permissions (
    guild_id INTEGER NOT NULL,
    role_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id INTEGER PRIMARY KEY,
    language TEXT NOT NULL DEFAULT 'en'
);

CREATE TABLE IF NOT EXISTS roblox_watches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    roblox_id INTEGER NOT NULL,
    roblox_name TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    ping_id INTEGER,                   -- role or user id to mention (NULL = no ping)
    ping_is_role INTEGER NOT NULL DEFAULT 0,
    last_online INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER,
    session_started_at TEXT,
    current_game_key TEXT,
    game_started_at TEXT,
    games_seen TEXT NOT NULL DEFAULT '[]',
    status_message_id INTEGER,
    UNIQUE(guild_id, roblox_id)
);
"""


@dataclass
class ServerRecord:
    id: int
    guild_id: int
    name: str
    host: str
    bedrock_host: Optional[str]
    port: Optional[int]
    status_channel_id: Optional[int]
    status_message_id: Optional[int]
    members_channel_id: Optional[int]
    language: str
    last_online: bool
    last_players: list = field(default_factory=list)
    created_by: Optional[int] = None

    @staticmethod
    def from_row(row: aiosqlite.Row) -> "ServerRecord":
        return ServerRecord(
            id=row["id"],
            guild_id=row["guild_id"],
            name=row["name"],
            host=row["host"],
            bedrock_host=row["bedrock_host"],
            port=row["port"],
            status_channel_id=row["status_channel_id"],
            status_message_id=row["status_message_id"],
            members_channel_id=row["members_channel_id"],
            language=row["language"],
            last_online=bool(row["last_online"]),
            last_players=json.loads(row["last_players"] or "[]"),
            created_by=row["created_by"],
        )


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn: Optional[aiosqlite.Connection] = None

    async def connect(self):
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA foreign_keys = ON;")
        await self.conn.executescript(SCHEMA)
        await self.conn.commit()
        await self._migrate()

    async def _migrate(self):
        """Light-weight migration for DBs created before a column existed."""
        cur = await self.conn.execute("PRAGMA table_info(servers)")
        cols = {row["name"] for row in await cur.fetchall()}
        if "bedrock_host" not in cols:
            await self.conn.execute("ALTER TABLE servers ADD COLUMN bedrock_host TEXT")
            await self.conn.commit()
        cur = await self.conn.execute("PRAGMA table_info(roblox_watches)")
        watch_cols = {row["name"] for row in await cur.fetchall()}
        for name, definition in (
            ("session_started_at", "TEXT"),
            ("current_game_key", "TEXT"),
            ("game_started_at", "TEXT"),
            ("games_seen", "TEXT NOT NULL DEFAULT '[]'"),
            ("status_message_id", "INTEGER"),
        ):
            if name not in watch_cols:
                await self.conn.execute(f"ALTER TABLE roblox_watches ADD COLUMN {name} {definition}")
        await self.conn.execute(
            "UPDATE roblox_watches SET ping_id = created_by, ping_is_role = 0 "
            "WHERE ping_id IS NULL AND created_by IS NOT NULL"
        )
        await self.conn.commit()

    async def close(self):
        if self.conn:
            await self.conn.close()

    # ---------------------------------------------------------------- servers
    async def add_server(
        self, guild_id: int, name: str, host: str, port: Optional[int],
        status_channel_id: Optional[int], created_by: int,
        bedrock_host: Optional[str] = None,
    ) -> ServerRecord:
        cur = await self.conn.execute(
            """INSERT INTO servers (guild_id, name, host, bedrock_host, port, status_channel_id, created_by)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (guild_id, name, host, bedrock_host, port, status_channel_id, created_by),
        )
        await self.conn.commit()
        return await self.get_server_by_id(cur.lastrowid)

    async def get_server(self, guild_id: int, name: str) -> Optional[ServerRecord]:
        cur = await self.conn.execute(
            "SELECT * FROM servers WHERE guild_id = ? AND name = ? COLLATE NOCASE",
            (guild_id, name),
        )
        row = await cur.fetchone()
        return ServerRecord.from_row(row) if row else None

    async def get_server_by_id(self, server_id: int) -> Optional[ServerRecord]:
        cur = await self.conn.execute("SELECT * FROM servers WHERE id = ?", (server_id,))
        row = await cur.fetchone()
        return ServerRecord.from_row(row) if row else None

    async def list_servers(self, guild_id: int) -> list[ServerRecord]:
        cur = await self.conn.execute(
            "SELECT * FROM servers WHERE guild_id = ? ORDER BY name COLLATE NOCASE", (guild_id,)
        )
        rows = await cur.fetchall()
        return [ServerRecord.from_row(r) for r in rows]

    async def all_servers(self) -> list[ServerRecord]:
        cur = await self.conn.execute("SELECT * FROM servers")
        rows = await cur.fetchall()
        return [ServerRecord.from_row(r) for r in rows]

    async def remove_server(self, server_id: int):
        await self.conn.execute("DELETE FROM servers WHERE id = ?", (server_id,))
        await self.conn.execute("DELETE FROM notify_subscriptions WHERE server_id = ?", (server_id,))
        await self.conn.commit()

    async def edit_server(self, server_id: int, **fields):
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [server_id]
        await self.conn.execute(f"UPDATE servers SET {cols} WHERE id = ?", values)
        await self.conn.commit()

    async def set_status_message(self, server_id: int, channel_id: int, message_id: int):
        await self.edit_server(server_id, status_channel_id=channel_id, status_message_id=message_id)

    async def update_live_state(self, server_id: int, online: bool, players: list[str]):
        await self.edit_server(
            server_id,
            last_online=int(online),
            last_players=json.dumps(players),
        )

    # ----------------------------------------------------------- subscriptions
    async def toggle_notify(self, server_id: int, user_id: int) -> bool:
        """Returns True if notifications are now ENABLED, False if disabled."""
        cur = await self.conn.execute(
            "SELECT 1 FROM notify_subscriptions WHERE server_id = ? AND user_id = ?",
            (server_id, user_id),
        )
        exists = await cur.fetchone()
        if exists:
            await self.conn.execute(
                "DELETE FROM notify_subscriptions WHERE server_id = ? AND user_id = ?",
                (server_id, user_id),
            )
            await self.conn.commit()
            return False
        else:
            await self.conn.execute(
                "INSERT INTO notify_subscriptions (server_id, user_id) VALUES (?, ?)",
                (server_id, user_id),
            )
            await self.conn.commit()
            return True

    async def get_notify_subscribers(self, server_id: int) -> list[int]:
        cur = await self.conn.execute(
            "SELECT user_id FROM notify_subscriptions WHERE server_id = ?", (server_id,)
        )
        rows = await cur.fetchall()
        return [r["user_id"] for r in rows]

    async def clear_notify_subscribers(self, server_id: int):
        await self.conn.execute("DELETE FROM notify_subscriptions WHERE server_id = ?", (server_id,))
        await self.conn.commit()

    # ------------------------------------------------------------- permissions
    async def add_permission_role(self, guild_id: int, role_id: int):
        await self.conn.execute(
            "INSERT OR IGNORE INTO permissions (guild_id, role_id) VALUES (?, ?)",
            (guild_id, role_id),
        )
        await self.conn.commit()

    async def get_permission_roles(self, guild_id: int) -> list[int]:
        cur = await self.conn.execute(
            "SELECT role_id FROM permissions WHERE guild_id = ?", (guild_id,)
        )
        rows = await cur.fetchall()
        return [r["role_id"] for r in rows]

    # ----------------------------------------------------------- user settings
    async def get_user_language(self, user_id: int) -> str:
        cur = await self.conn.execute(
            "SELECT language FROM user_settings WHERE user_id = ?", (user_id,)
        )
        row = await cur.fetchone()
        return row["language"] if row else "en"

    async def set_user_language(self, user_id: int, language: str):
        await self.conn.execute(
            """INSERT INTO user_settings (user_id, language) VALUES (?, ?)
               ON CONFLICT(user_id) DO UPDATE SET language = excluded.language""",
            (user_id, language),
        )
        await self.conn.commit()

    # ------------------------------------------------------------ roblox watch
    async def add_roblox_watch(
        self, guild_id: int, roblox_id: int, roblox_name: str, channel_id: int,
        ping_id: Optional[int], ping_is_role: bool, created_by: int,
        last_online: bool = False,
    ) -> bool:
        """Insert or update a watch. Returns True if it was newly created.

        On update only the channel / ping / name change; the stored online
        state is kept so re-running /rbx doesn't trigger a false alert."""
        cur = await self.conn.execute(
            "SELECT 1 FROM roblox_watches WHERE guild_id = ? AND roblox_id = ?",
            (guild_id, roblox_id),
        )
        existed = await cur.fetchone() is not None
        await self.conn.execute(
            """INSERT INTO roblox_watches
                   (guild_id, roblox_id, roblox_name, channel_id, ping_id,
                    ping_is_role, last_online, created_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(guild_id, roblox_id) DO UPDATE SET
                   roblox_name = excluded.roblox_name,
                   channel_id = excluded.channel_id,
                   ping_id = excluded.ping_id,
                   ping_is_role = excluded.ping_is_role""",
            (guild_id, roblox_id, roblox_name, channel_id, ping_id,
             int(ping_is_role), int(last_online), created_by),
        )
        await self.conn.commit()
        return not existed

    async def remove_roblox_watch(self, guild_id: int, roblox_id: int) -> bool:
        cur = await self.conn.execute(
            "DELETE FROM roblox_watches WHERE guild_id = ? AND roblox_id = ?",
            (guild_id, roblox_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def list_roblox_watches(self, guild_id: int) -> list[aiosqlite.Row]:
        cur = await self.conn.execute(
            "SELECT * FROM roblox_watches WHERE guild_id = ? ORDER BY roblox_name COLLATE NOCASE",
            (guild_id,),
        )
        return await cur.fetchall()

    async def all_roblox_watches(self) -> list[aiosqlite.Row]:
        cur = await self.conn.execute("SELECT * FROM roblox_watches")
        return await cur.fetchall()

    async def set_roblox_online(self, watch_id: int, online: bool):
        await self.conn.execute(
            "UPDATE roblox_watches SET last_online = ? WHERE id = ?", (int(online), watch_id)
        )
        await self.conn.commit()

    async def update_roblox_presence(
        self, watch_id: int, *, online: bool, session_started_at: Optional[str],
        game_key: Optional[str], game_started_at: Optional[str], games_seen: list[dict],
    ):
        await self.conn.execute(
            """UPDATE roblox_watches SET last_online = ?, session_started_at = ?,
               current_game_key = ?, game_started_at = ?, games_seen = ? WHERE id = ?""",
            (int(online), session_started_at, game_key, game_started_at,
             json.dumps(games_seen), watch_id),
        )
        await self.conn.commit()

    async def set_roblox_status_message(self, watch_id: int, message_id: Optional[int]):
        await self.conn.execute(
            "UPDATE roblox_watches SET status_message_id = ? WHERE id = ?",
            (message_id, watch_id),
        )
        await self.conn.commit()
