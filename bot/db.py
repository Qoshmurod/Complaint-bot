"""SQLite persistence layer (aiosqlite)."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiosqlite

from bot.texts import STATUSES

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id      INTEGER PRIMARY KEY,
    consented_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS appeals (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id          INTEGER NOT NULL,
    is_anonymous     INTEGER NOT NULL CHECK (is_anonymous IN (0, 1)),
    region           TEXT    NOT NULL,
    district         TEXT    NOT NULL,
    full_name        TEXT,
    phone            TEXT,
    body             TEXT    NOT NULL,
    status           TEXT    NOT NULL DEFAULT 'new'
                     CHECK (status IN ('new','accepted','in_progress','resolved','rejected')),
    created_at       TEXT    NOT NULL,
    updated_at       TEXT    NOT NULL,
    group_message_id INTEGER,
    -- Anonymous appeals must never carry personal data.
    CHECK (is_anonymous = 0 OR (full_name IS NULL AND phone IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_appeals_user_created ON appeals (user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_appeals_undelivered ON appeals (id) WHERE group_message_id IS NULL;

CREATE TABLE IF NOT EXISTS attachments (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    appeal_id INTEGER NOT NULL REFERENCES appeals (id) ON DELETE CASCADE,
    kind      TEXT    NOT NULL CHECK (kind IN ('photo','video','document','voice','audio','video_note')),
    file_id   TEXT    NOT NULL,
    caption   TEXT
);
CREATE INDEX IF NOT EXISTS idx_attachments_appeal ON attachments (appeal_id);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


@dataclass(frozen=True)
class Attachment:
    kind: str
    file_id: str
    caption: str | None = None


@dataclass(frozen=True)
class Appeal:
    id: int
    user_id: int
    is_anonymous: bool
    region: str
    district: str
    full_name: str | None
    phone: str | None
    body: str
    status: str
    created_at: datetime
    updated_at: datetime
    group_message_id: int | None

    @property
    def number(self) -> str:
        return f"{self.id:06d}"

    @classmethod
    def from_row(cls, row: aiosqlite.Row) -> "Appeal":
        return cls(
            id=row["id"],
            user_id=row["user_id"],
            is_anonymous=bool(row["is_anonymous"]),
            region=row["region"],
            district=row["district"],
            full_name=row["full_name"],
            phone=row["phone"],
            body=row["body"],
            status=row["status"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            group_message_id=row["group_message_id"],
        )


class Database:
    def __init__(self, path: str):
        self.path = path
        self._conn: aiosqlite.Connection | None = None
        # One connection is shared by all handlers, so its transaction is shared too.
        # Serialise writes so one coroutine's commit/rollback never lands inside
        # another coroutine's half-done transaction.
        self._write_lock = asyncio.Lock()

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected")
        return self._conn

    async def connect(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA foreign_keys = ON")
        await self._conn.execute("PRAGMA journal_mode = WAL")
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    # --- consent -----------------------------------------------------------
    async def set_consent(self, user_id: int) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "INSERT INTO users (user_id, consented_at) VALUES (?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET consented_at = excluded.consented_at",
                (user_id, utcnow().isoformat()),
            )
            await self.conn.commit()

    async def revoke_consent(self, user_id: int) -> None:
        async with self._write_lock:
            await self.conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
            await self.conn.commit()

    async def has_consent(self, user_id: int) -> bool:
        async with self.conn.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)) as cur:
            return await cur.fetchone() is not None

    # --- appeals -----------------------------------------------------------
    async def count_recent(self, user_id: int, hours: int = 24) -> int:
        since = (utcnow() - timedelta(hours=hours)).isoformat()
        async with self.conn.execute(
            "SELECT COUNT(*) FROM appeals WHERE user_id = ? AND created_at >= ?", (user_id, since)
        ) as cur:
            (count,) = await cur.fetchone()
            return count

    async def create_appeal(
        self,
        *,
        user_id: int,
        is_anonymous: bool,
        region: str,
        district: str,
        body: str,
        full_name: str | None,
        phone: str | None,
        attachments: list[Attachment],
    ) -> Appeal:
        if is_anonymous:
            full_name = phone = None
        now = utcnow().isoformat()
        async with self._write_lock:
            try:
                cur = await self.conn.execute(
                    "INSERT INTO appeals (user_id, is_anonymous, region, district, full_name, "
                    "phone, body, status, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)",
                    (user_id, int(is_anonymous), region, district, full_name, phone, body, now, now),
                )
                appeal_id = cur.lastrowid
                await self.conn.executemany(
                    "INSERT INTO attachments (appeal_id, kind, file_id, caption) VALUES (?, ?, ?, ?)",
                    [(appeal_id, a.kind, a.file_id, a.caption) for a in attachments],
                )
                await self.conn.commit()
            except Exception:
                await self.conn.rollback()
                raise
        appeal = await self.get_appeal(appeal_id)
        assert appeal is not None
        return appeal

    async def get_appeal(self, appeal_id: int) -> Appeal | None:
        async with self.conn.execute("SELECT * FROM appeals WHERE id = ?", (appeal_id,)) as cur:
            row = await cur.fetchone()
            return Appeal.from_row(row) if row else None

    async def get_attachments(self, appeal_id: int) -> list[Attachment]:
        async with self.conn.execute(
            "SELECT kind, file_id, caption FROM attachments WHERE appeal_id = ? ORDER BY id",
            (appeal_id,),
        ) as cur:
            return [Attachment(r["kind"], r["file_id"], r["caption"]) for r in await cur.fetchall()]

    async def list_user_appeals(self, user_id: int, limit: int = 10) -> list[Appeal]:
        async with self.conn.execute(
            "SELECT * FROM appeals WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
        ) as cur:
            return [Appeal.from_row(r) for r in await cur.fetchall()]

    async def list_undelivered(self, min_age_sec: int = 120) -> list[Appeal]:
        # Skip very fresh rows: their submit handler is still delivering them.
        before = (utcnow() - timedelta(seconds=min_age_sec)).isoformat()
        async with self.conn.execute(
            "SELECT * FROM appeals WHERE group_message_id IS NULL AND created_at <= ? ORDER BY id",
            (before,),
        ) as cur:
            return [Appeal.from_row(r) for r in await cur.fetchall()]

    async def set_group_message(self, appeal_id: int, message_id: int) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "UPDATE appeals SET group_message_id = ? WHERE id = ?", (message_id, appeal_id)
            )
            await self.conn.commit()

    async def set_status(self, appeal_id: int, status: str) -> Appeal | None:
        """Update status. Returns the updated appeal, or None if nothing changed."""
        if status not in STATUSES:
            raise ValueError(f"Unknown status: {status}")
        async with self._write_lock:
            cur = await self.conn.execute(
                "UPDATE appeals SET status = ?, updated_at = ? WHERE id = ? AND status <> ?",
                (status, utcnow().isoformat(), appeal_id, status),
            )
            await self.conn.commit()
        if cur.rowcount == 0:
            return None
        return await self.get_appeal(appeal_id)
