"""SQLite persistence layer (aiosqlite)."""
import asyncio
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiosqlite

from bot.regions import REGIONS, region_code
from bot.texts import STATUSES

# Kept separate so the table can be rebuilt when its CHECK constraint changes.
APPEALS_TABLE = """
CREATE TABLE IF NOT EXISTS {name} (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id          INTEGER NOT NULL,
    is_anonymous     INTEGER NOT NULL CHECK (is_anonymous IN (0, 1)),
    region           TEXT    NOT NULL,
    district         TEXT    NOT NULL,
    full_name        TEXT,
    phone            TEXT,
    body             TEXT    NOT NULL,
    status           TEXT    NOT NULL DEFAULT 'new'
                     CHECK (status IN ('new','accepted','in_progress','info_needed','resolved','rejected')),
    created_at       TEXT    NOT NULL,
    updated_at       TEXT    NOT NULL,
    group_message_id INTEGER,
    -- Responsible person (Telegram id) of the appeal's region, set when it is created
    -- or when a responsible person is first set for the region.
    assigned_to      INTEGER,
    assigned_at      TEXT,
    -- When the appeal was resolved/rejected; NULL while it is open. Used for deadlines.
    closed_at        TEXT,
    -- Extended deadline (extra checking allowed by law); NULL = the usual DEADLINE_DAYS.
    due_at           TEXT,
    extended_by      INTEGER,
    extended_at      TEXT,
    -- Anonymous appeals must never carry personal data.
    CHECK (is_anonymous = 0 OR (full_name IS NULL AND phone IS NULL))
);
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id      INTEGER PRIMARY KEY,
    consented_at TEXT NOT NULL
);

""" + APPEALS_TABLE.format(name="appeals") + """
CREATE INDEX IF NOT EXISTS idx_appeals_user_created ON appeals (user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_appeals_undelivered ON appeals (id) WHERE group_message_id IS NULL;

CREATE TABLE IF NOT EXISTS attachments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    appeal_id      INTEGER NOT NULL REFERENCES appeals (id) ON DELETE CASCADE,
    kind           TEXT    NOT NULL CHECK (kind IN ('photo','video','document','voice','audio','video_note')),
    file_id        TEXT    NOT NULL,
    caption        TEXT
);
CREATE INDEX IF NOT EXISTS idx_attachments_appeal ON attachments (appeal_id);

-- Two-way conversation between the control group and the citizen, per appeal.
CREATE TABLE IF NOT EXISTS messages (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    appeal_id        INTEGER NOT NULL REFERENCES appeals (id) ON DELETE CASCADE,
    -- to_user: operator -> citizen; from_user: citizen -> operators;
    -- note: operator's internal note (#note), never sent to the citizen.
    direction        TEXT    NOT NULL CHECK (direction IN ('to_user','from_user','note')),
    kind             TEXT    NOT NULL
                     CHECK (kind IN ('text','photo','video','document','voice','audio','video_note')),
    text             TEXT,
    file_id          TEXT,
    -- Message id in the control group (operator's message, or the bot's copy of the citizen's).
    group_message_id INTEGER NOT NULL,
    -- Message id in the citizen's private chat (bot's copy, or the citizen's own message).
    -- NULL for internal notes.
    user_message_id  INTEGER,
    -- Telegram id of the operator (to_user / note), for internal audit only. Never shown
    -- to the citizen.
    staff_id         INTEGER,
    created_at       TEXT    NOT NULL,
    CHECK ((direction = 'note') = (user_message_id IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_messages_appeal ON messages (appeal_id, direction, created_at);

-- One responsible person per region (region code from bot/regions.py).
CREATE TABLE IF NOT EXISTS responsibles (
    region_code TEXT    PRIMARY KEY,
    user_id     INTEGER NOT NULL,
    set_by      INTEGER,
    set_at      TEXT    NOT NULL
);

-- Display names of staff (responsible persons), as they were when last set.
CREATE TABLE IF NOT EXISTS staff (
    user_id    INTEGER PRIMARY KEY,
    name       TEXT    NOT NULL,
    updated_at TEXT    NOT NULL
);

-- Small key/value store (e.g. which weekly report was already sent).
CREATE TABLE IF NOT EXISTS bot_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Access control. The owner is not stored here: the owner comes from OWNER_ID.
CREATE TABLE IF NOT EXISTS roles (
    user_id    INTEGER PRIMARY KEY,
    role       TEXT    NOT NULL CHECK (role IN ('operator','super','viewer')),
    name       TEXT    NOT NULL,
    granted_by INTEGER,
    granted_at TEXT    NOT NULL
);

-- At most one row per person: a waiting request, or the last rejection
-- (for the 24-hour wait before a new request).
CREATE TABLE IF NOT EXISTS access_requests (
    user_id      INTEGER PRIMARY KEY,
    name         TEXT    NOT NULL,
    username     TEXT,
    requested_at TEXT    NOT NULL,
    status       TEXT    NOT NULL CHECK (status IN ('pending','rejected')),
    decided_at   TEXT
);

-- Audit log of every access decision; rows are never deleted.
CREATE TABLE IF NOT EXISTS role_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    action     TEXT    NOT NULL CHECK (action IN ('request','grant','change','remove','reject')),
    role       TEXT,
    by_user    INTEGER,
    created_at TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_role_events_user ON role_events (user_id, created_at);

-- Every Telegram message (in either chat) that belongs to a conversation, so a reply
-- to any of them can be routed back to its appeal.
CREATE TABLE IF NOT EXISTS message_refs (
    chat_id    INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    dialog_id  INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
    PRIMARY KEY (chat_id, message_id)
);
"""


CLOSED_STATUSES = frozenset({"resolved", "rejected"})

# Storage columns of `attachments`, added to existing databases on start.
# store_status: 'stored'  - downloaded to FILES_DIR, local_path and sha256 set;
#               'remote'  - over the 20 MB Bot API limit, kept as file_id only;
#               'pending' - not downloaded yet (or a download failed), retried later;
#               'failed'  - gave up after STORE_MAX_ATTEMPTS tries, file_id only.
ATTACHMENT_STORAGE_COLUMNS = {
    "file_unique_id": "TEXT",
    "file_size": "INTEGER",
    "local_path": "TEXT",
    "sha256": "TEXT",
    "store_status": (
        "TEXT NOT NULL DEFAULT 'pending' "
        "CHECK (store_status IN ('stored','remote','pending','failed'))"
    ),
    "store_attempts": "INTEGER NOT NULL DEFAULT 0",
}
# Same columns on `messages` (two-way conversation files). Text messages have no file,
# so store_status stays NULL for them.
MESSAGE_STORAGE_COLUMNS = {
    **{k: v for k, v in ATTACHMENT_STORAGE_COLUMNS.items() if k != "store_status"},
    "store_status": (
        "TEXT CHECK (store_status IS NULL "
        "OR store_status IN ('stored','remote','pending','failed'))"
    ),
}
STORE_MAX_ATTEMPTS = 5
APPEAL_ASSIGNMENT_COLUMNS = {
    "assigned_to": "INTEGER",
    "assigned_at": "TEXT",
    "closed_at": "TEXT",
}
APPEAL_EXTENSION_COLUMNS = {
    "due_at": "TEXT",
    "extended_by": "INTEGER",
    "extended_at": "TEXT",
}
# Tables whose rows carry a Telegram file that is downloaded and hashed.
FILE_TABLES = ("attachments", "messages")


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


@dataclass(frozen=True)
class Attachment:
    kind: str
    file_id: str
    caption: str | None = None
    file_unique_id: str | None = None
    file_size: int | None = None
    # Set once the file is downloaded to our server (files up to 20 MB).
    local_path: str | None = None
    sha256: str | None = None
    store_status: str = "pending"

    @property
    def stored_locally(self) -> bool:
        return self.store_status == "stored" and self.local_path is not None


@dataclass(frozen=True)
class StoredAttachment:
    """An attachment row, with its id, for the background download job."""

    id: int
    appeal_id: int
    attachment: Attachment
    attempts: int
    table: str = "attachments"


@dataclass(frozen=True)
class DialogMessage:
    id: int
    appeal_id: int
    direction: str  # 'to_user' (operator -> citizen) or 'from_user' (citizen -> operator)
    kind: str
    text: str | None
    file_id: str | None
    group_message_id: int
    user_message_id: int | None
    staff_id: int | None
    created_at: datetime
    file_unique_id: str | None = None
    file_size: int | None = None
    local_path: str | None = None
    sha256: str | None = None
    store_status: str | None = None  # None for text messages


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
    assigned_to: int | None = None
    assigned_at: datetime | None = None
    closed_at: datetime | None = None
    due_at: datetime | None = None  # set only when the deadline was extended
    extended_by: int | None = None
    extended_at: datetime | None = None

    @property
    def number(self) -> str:
        return f"{self.id:06d}"

    @property
    def is_closed(self) -> bool:
        """Closed appeals no longer accept messages from the citizen."""
        return self.status in CLOSED_STATUSES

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
            assigned_to=row["assigned_to"],
            assigned_at=_dt(row["assigned_at"]),
            closed_at=_dt(row["closed_at"]),
            due_at=_dt(row["due_at"]),
            extended_by=row["extended_by"],
            extended_at=_dt(row["extended_at"]),
        )

    @property
    def is_extended(self) -> bool:
        return self.due_at is not None

    def deadline(self, deadline_days: int) -> datetime:
        """When the appeal is due: the extended date, or DEADLINE_DAYS after receipt."""
        return self.due_at or self.created_at + timedelta(days=deadline_days)


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


@dataclass(frozen=True)
class StaffRole:
    user_id: int
    role: str  # 'operator' / 'super' / 'viewer'
    name: str
    granted_by: int | None
    granted_at: datetime


@dataclass(frozen=True)
class AccessRequest:
    user_id: int
    name: str
    username: str | None
    requested_at: datetime
    status: str  # 'pending' / 'rejected'
    decided_at: datetime | None


@dataclass(frozen=True)
class Responsible:
    region_code: str
    user_id: int
    name: str
    set_at: datetime


@dataclass(frozen=True)
class AppealRow:
    """The fields the weekly report needs."""

    region: str
    district: str
    assigned_to: int | None
    created_at: datetime
    closed_at: datetime | None
    status: str = "new"
    due_at: datetime | None = None  # extended deadline, None = the usual one


def _attachment(r: aiosqlite.Row) -> Attachment:
    return Attachment(
        kind=r["kind"],
        file_id=r["file_id"],
        # `messages` rows keep their caption in `text`.
        caption=r["caption"] if "caption" in r.keys() else r["text"],
        file_unique_id=r["file_unique_id"],
        file_size=r["file_size"],
        local_path=r["local_path"],
        sha256=r["sha256"],
        store_status=r["store_status"],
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
        await self._migrate()

    async def _migrate(self) -> None:
        """Upgrade databases created by older versions.

        SQLite cannot change a CHECK constraint in place, so `appeals` is rebuilt when
        its status list lacks 'info_needed'. Data and ids are kept.
        """
        await self._migrate_attachments()
        await self._migrate_appeals_status()
        await self._migrate_assignment()
        await self._add_columns("appeals", APPEAL_EXTENSION_COLUMNS)
        await self._migrate_roles_check()

    async def _migrate_roles_check(self) -> None:
        """Allow the 'viewer' role (reports only): rebuild `roles` with the new CHECK."""
        async with self.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'roles'"
        ) as cur:
            (sql,) = await cur.fetchone()
        if "'viewer'" in sql:
            return
        new_sql = sql.replace(
            "CHECK (role IN ('operator','super'))", "CHECK (role IN ('operator','super','viewer'))"
        ).replace("CREATE TABLE roles", "CREATE TABLE roles_new", 1)
        if "'viewer'" not in new_sql or "roles_new" not in new_sql:
            raise RuntimeError("Unexpected schema of table roles; cannot add the viewer role")
        try:
            await self.conn.execute("BEGIN")
            await self.conn.execute(new_sql)
            await self.conn.execute("INSERT INTO roles_new SELECT * FROM roles")
            await self.conn.execute("DROP TABLE roles")
            await self.conn.execute("ALTER TABLE roles_new RENAME TO roles")
            await self.conn.commit()
        except Exception:
            await self.conn.rollback()
            raise

    async def _migrate_appeals_status(self) -> None:
        async with self.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'appeals'"
        ) as cur:
            (sql,) = await cur.fetchone()
        if "'info_needed'" in sql:
            return
        cols = (
            "id, user_id, is_anonymous, region, district, full_name, phone, body, status, "
            "created_at, updated_at, group_message_id"
        )
        await self.conn.execute("PRAGMA foreign_keys = OFF")
        try:
            await self.conn.execute("BEGIN")
            await self.conn.execute(APPEALS_TABLE.format(name="appeals_new"))
            await self.conn.execute(
                f"INSERT INTO appeals_new ({cols}) SELECT {cols} FROM appeals"
            )
            await self.conn.execute("DROP TABLE appeals")
            await self.conn.execute("ALTER TABLE appeals_new RENAME TO appeals")
            for stmt in SCHEMA.split(";"):
                if "INDEX" in stmt and "ON appeals" in stmt:
                    await self.conn.execute(stmt)
            async with self.conn.execute("PRAGMA foreign_key_check") as cur:
                if await cur.fetchone() is not None:
                    raise RuntimeError("foreign key check failed after migrating appeals")
            await self.conn.commit()
        except Exception:
            await self.conn.rollback()
            raise
        finally:
            await self.conn.execute("PRAGMA foreign_keys = ON")

    async def _migrate_assignment(self) -> None:
        """Add assigned_to / assigned_at / closed_at to `appeals`.

        Appeals that are already closed get closed_at = updated_at (the last status change,
        which is when they were closed). Unassigned appeals get their region's current
        responsible person, if one is set.
        """
        await self._add_columns("appeals", APPEAL_ASSIGNMENT_COLUMNS)
        # Idempotent: set_status always fills closed_at, so only old rows match.
        closed = ",".join(f"'{s}'" for s in sorted(CLOSED_STATUSES))
        await self.conn.execute(
            f"UPDATE appeals SET closed_at = updated_at "
            f"WHERE closed_at IS NULL AND status IN ({closed})"
        )
        await self.conn.commit()
        await self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_appeals_created ON appeals (created_at)"
        )
        await self.conn.commit()
        async with self.conn.execute("SELECT region_code, user_id FROM responsibles") as cur:
            rows = await cur.fetchall()
        for row in rows:
            await self._assign_unassigned(row["region_code"], row["user_id"])

    async def _add_columns(self, table: str, columns: dict[str, str]) -> bool:
        async with self.conn.execute(f"PRAGMA table_info({table})") as cur:
            have = {r["name"] for r in await cur.fetchall()}
        missing = [(n, t) for n, t in columns.items() if n not in have]
        try:
            for name, decl in missing:
                await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
            await self.conn.commit()
        except Exception:
            await self.conn.rollback()
            raise
        return bool(missing)

    async def _migrate_attachments(self) -> None:
        """Add the local storage / SHA-256 columns to `attachments` and `messages`.

        Rows that already had a file get store_status 'pending', so the background job
        downloads and hashes them too (files up to 20 MB).
        """
        await self._add_storage_columns("attachments", ATTACHMENT_STORAGE_COLUMNS)
        if await self._add_storage_columns("messages", MESSAGE_STORAGE_COLUMNS):
            await self.conn.execute(
                "UPDATE messages SET store_status = 'pending' "
                "WHERE file_id IS NOT NULL AND store_status IS NULL"
            )
            await self.conn.commit()

    async def _add_storage_columns(self, table: str, columns: dict[str, str]) -> bool:
        """Add missing columns. Returns True if anything was added."""
        async with self.conn.execute(f"PRAGMA table_info({table})") as cur:
            have = {r["name"] for r in await cur.fetchall()}
        missing = [(n, t) for n, t in columns.items() if n not in have]
        if not missing:
            return False
        try:
            for name, decl in missing:
                await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
            await self.conn.execute(
                f"CREATE INDEX IF NOT EXISTS idx_{table}_pending "
                f"ON {table} (id) WHERE store_status = 'pending'"
            )
            await self.conn.commit()
        except Exception:
            await self.conn.rollback()
            raise
        return True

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
        code = region_code(region)
        async with self._write_lock:
            try:
                # Auto-assign to the region's responsible person, if one is set.
                assignee = None
                if code is not None:
                    async with self.conn.execute(
                        "SELECT user_id FROM responsibles WHERE region_code = ?", (code,)
                    ) as c:
                        row = await c.fetchone()
                    assignee = row["user_id"] if row else None
                cur = await self.conn.execute(
                    "INSERT INTO appeals (user_id, is_anonymous, region, district, full_name, "
                    "phone, body, status, created_at, updated_at, assigned_to, assigned_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?, ?)",
                    (
                        user_id, int(is_anonymous), region, district, full_name, phone, body,
                        now, now, assignee, now if assignee is not None else None,
                    ),
                )
                appeal_id = cur.lastrowid
                await self.conn.executemany(
                    "INSERT INTO attachments (appeal_id, kind, file_id, caption, file_unique_id, "
                    "file_size, local_path, sha256, store_status) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            appeal_id, a.kind, a.file_id, a.caption, a.file_unique_id,
                            a.file_size, a.local_path, a.sha256, a.store_status,
                        )
                        for a in attachments
                    ],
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
            "SELECT * FROM attachments WHERE appeal_id = ? ORDER BY id", (appeal_id,)
        ) as cur:
            return [_attachment(r) for r in await cur.fetchall()]

    async def list_pending_attachments(self, limit: int = 20) -> list[StoredAttachment]:
        """Files still to download: appeal attachments, then conversation files."""
        out: list[StoredAttachment] = []
        for table in FILE_TABLES:
            async with self.conn.execute(
                f"SELECT * FROM {table} WHERE store_status = 'pending' ORDER BY id LIMIT ?",
                (limit - len(out),),
            ) as cur:
                out += [
                    StoredAttachment(
                        r["id"], r["appeal_id"], _attachment(r), r["store_attempts"], table
                    )
                    for r in await cur.fetchall()
                ]
            if len(out) >= limit:
                break
        return out

    async def update_attachment_storage(
        self,
        attachment_id: int,
        *,
        store_status: str,
        local_path: str | None = None,
        sha256: str | None = None,
        file_size: int | None = None,
        failed_attempt: bool = False,
        table: str = "attachments",
    ) -> None:
        if table not in FILE_TABLES:
            raise ValueError(f"Unknown table: {table}")
        async with self._write_lock:
            await self.conn.execute(
                f"UPDATE {table} SET store_status = ?, local_path = COALESCE(?, local_path), "
                "sha256 = COALESCE(?, sha256), file_size = COALESCE(?, file_size), "
                "store_attempts = store_attempts + ? WHERE id = ?",
                (store_status, local_path, sha256, file_size, int(failed_attempt), attachment_id),
            )
            await self.conn.commit()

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
        now = utcnow().isoformat()
        # closed_at: set when the appeal is closed, kept when it moves between the two
        # closed statuses, cleared when it is reopened.
        closed_at = now if status in CLOSED_STATUSES else None
        async with self._write_lock:
            cur = await self.conn.execute(
                "UPDATE appeals SET status = ?, updated_at = ?, "
                "closed_at = CASE WHEN ? IS NULL THEN NULL ELSE COALESCE(closed_at, ?) END "
                "WHERE id = ? AND status <> ?",
                (status, now, closed_at, closed_at, appeal_id, status),
            )
            await self.conn.commit()
        if cur.rowcount == 0:
            return None
        return await self.get_appeal(appeal_id)

    async def extend_deadline(
        self, appeal_id: int, due_at: datetime, by: int, latest: datetime
    ) -> Appeal | None:
        """Extend the deadline of an open appeal once, before its usual deadline passes.

        `latest` is the usual deadline: after it an extension is refused, so a missed
        deadline cannot be hidden. Returns the updated appeal, or None when refused
        (closed, already extended, too late, or no such appeal).
        """
        closed = ",".join(f"'{s}'" for s in sorted(CLOSED_STATUSES))
        now = utcnow()
        if now > latest:
            return None
        async with self._write_lock:
            cur = await self.conn.execute(
                f"UPDATE appeals SET due_at = ?, extended_by = ?, extended_at = ?, updated_at = ? "
                f"WHERE id = ? AND due_at IS NULL AND status NOT IN ({closed})",
                (_iso(due_at), by, now.isoformat(), now.isoformat(), appeal_id),
            )
            await self.conn.commit()
        if cur.rowcount == 0:
            return None
        return await self.get_appeal(appeal_id)

    # --- two-way messages --------------------------------------------------
    async def add_dialog_message(
        self,
        *,
        appeal_id: int,
        direction: str,
        kind: str,
        text: str | None,
        file_id: str | None,
        group_message_id: int,
        user_message_id: int | None,
        refs: list[tuple[int, int]],
        staff_id: int | None = None,
        stored: Attachment | None = None,
    ) -> int:
        """Store one conversation message and the (chat_id, message_id) pairs that map to it.

        `stored` is the message's file with its storage fields (local copy, SHA-256).
        """
        f = stored if file_id is not None else None
        async with self._write_lock:
            try:
                cur = await self.conn.execute(
                    "INSERT INTO messages (appeal_id, direction, kind, text, file_id, "
                    "group_message_id, user_message_id, staff_id, created_at, "
                    "file_unique_id, file_size, local_path, sha256, store_status) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        appeal_id, direction, kind, text, file_id,
                        group_message_id, user_message_id, staff_id, utcnow().isoformat(),
                        f.file_unique_id if f else None,
                        f.file_size if f else None,
                        f.local_path if f else None,
                        f.sha256 if f else None,
                        (f.store_status if f else "pending") if file_id is not None else None,
                    ),
                )
                dialog_id = cur.lastrowid
                await self.conn.executemany(
                    "INSERT OR IGNORE INTO message_refs (chat_id, message_id, dialog_id) "
                    "VALUES (?, ?, ?)",
                    [(chat_id, message_id, dialog_id) for chat_id, message_id in refs],
                )
                await self.conn.commit()
            except Exception:
                await self.conn.rollback()
                raise
        return dialog_id

    async def find_appeal_by_group_message(self, group_id: int, message_id: int) -> Appeal | None:
        """Appeal whose header, or one of whose conversation messages, is `message_id`."""
        async with self.conn.execute(
            "SELECT * FROM appeals WHERE group_message_id = ? "
            "UNION ALL "
            "SELECT a.* FROM message_refs r "
            "JOIN messages m ON m.id = r.dialog_id JOIN appeals a ON a.id = m.appeal_id "
            "WHERE r.chat_id = ? AND r.message_id = ? LIMIT 1",
            (message_id, group_id, message_id),
        ) as cur:
            row = await cur.fetchone()
            return Appeal.from_row(row) if row else None

    async def find_appeal_by_user_message(self, user_id: int, message_id: int) -> Appeal | None:
        """Appeal of `user_id` that the private-chat message `message_id` belongs to."""
        async with self.conn.execute(
            "SELECT a.* FROM message_refs r "
            "JOIN messages m ON m.id = r.dialog_id JOIN appeals a ON a.id = m.appeal_id "
            "WHERE r.chat_id = ? AND r.message_id = ? AND a.user_id = ?",
            (user_id, message_id, user_id),
        ) as cur:
            row = await cur.fetchone()
            return Appeal.from_row(row) if row else None

    async def dialog_usage(self, appeal_id: int, hours: int = 24) -> tuple[int, datetime | None]:
        """Citizen messages on this appeal in the last `hours`, and the oldest one's time."""
        since = (utcnow() - timedelta(hours=hours)).isoformat()
        async with self.conn.execute(
            "SELECT COUNT(*), MIN(created_at) FROM messages "
            "WHERE appeal_id = ? AND direction = 'from_user' AND created_at >= ?",
            (appeal_id, since),
        ) as cur:
            count, oldest = await cur.fetchone()
            return count, datetime.fromisoformat(oldest) if oldest else None

    async def list_open_appeals(self, user_id: int, limit: int = 8) -> list[Appeal]:
        closed = ",".join(f"'{s}'" for s in sorted(CLOSED_STATUSES))
        async with self.conn.execute(
            f"SELECT * FROM appeals WHERE user_id = ? AND status NOT IN ({closed}) "
            "ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ) as cur:
            return [Appeal.from_row(r) for r in await cur.fetchall()]

    async def list_dialog(self, appeal_id: int) -> list[DialogMessage]:
        async with self.conn.execute(
            "SELECT * FROM messages WHERE appeal_id = ? ORDER BY id", (appeal_id,)
        ) as cur:
            return [
                DialogMessage(
                    id=r["id"],
                    appeal_id=r["appeal_id"],
                    direction=r["direction"],
                    kind=r["kind"],
                    text=r["text"],
                    file_id=r["file_id"],
                    group_message_id=r["group_message_id"],
                    user_message_id=r["user_message_id"],
                    staff_id=r["staff_id"],
                    created_at=datetime.fromisoformat(r["created_at"]),
                    file_unique_id=r["file_unique_id"],
                    file_size=r["file_size"],
                    local_path=r["local_path"],
                    sha256=r["sha256"],
                    store_status=r["store_status"],
                )
                for r in await cur.fetchall()
            ]

    # --- responsible persons ------------------------------------------------
    async def _assign_unassigned(self, code: str, user_id: int) -> int:
        """Give the region's unassigned appeals to `user_id`. Caller holds the lock."""
        name = REGIONS[code][0] if code in REGIONS else None
        if name is None:
            return 0
        cur = await self.conn.execute(
            "UPDATE appeals SET assigned_to = ?, assigned_at = ? "
            "WHERE region = ? AND assigned_to IS NULL",
            (user_id, utcnow().isoformat(), name),
        )
        await self.conn.commit()
        return cur.rowcount

    async def save_staff_name(self, user_id: int, name: str) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "INSERT INTO staff (user_id, name, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET name = excluded.name, "
                "updated_at = excluded.updated_at",
                (user_id, name, utcnow().isoformat()),
            )
            await self.conn.commit()

    async def set_responsible(
        self, code: str, user_id: int, name: str, set_by: int | None
    ) -> tuple[int, int]:
        """Make `user_id` the responsible person of region `code`.

        Unassigned appeals of the region (old ones too) and its still-open appeals of a
        previous responsible person go to `user_id`; closed appeals keep whoever had them.
        Returns (newly assigned, moved from the previous person).
        """
        if code not in REGIONS:
            raise ValueError(f"Unknown region: {code}")
        region = REGIONS[code][0]
        closed = ",".join(f"'{s}'" for s in sorted(CLOSED_STATUSES))
        now = utcnow().isoformat()
        async with self._write_lock:
            try:
                await self.conn.execute(
                    "INSERT INTO staff (user_id, name, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT (user_id) DO UPDATE SET name = excluded.name, "
                    "updated_at = excluded.updated_at",
                    (user_id, name, now),
                )
                await self.conn.execute(
                    "INSERT INTO responsibles (region_code, user_id, set_by, set_at) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT (region_code) DO UPDATE SET "
                    "user_id = excluded.user_id, set_by = excluded.set_by, set_at = excluded.set_at",
                    (code, user_id, set_by, now),
                )
                moved = await self.conn.execute(
                    f"UPDATE appeals SET assigned_to = ?, assigned_at = ? "
                    f"WHERE region = ? AND assigned_to IS NOT NULL AND assigned_to <> ? "
                    f"AND status NOT IN ({closed})",
                    (user_id, now, region, user_id),
                )
                moved_count = moved.rowcount
                await self.conn.commit()
            except Exception:
                await self.conn.rollback()
                raise
            assigned = await self._assign_unassigned(code, user_id)
        return assigned, moved_count

    async def remove_responsible(self, code: str) -> bool:
        """New appeals of the region stay unassigned; existing ones keep their person."""
        async with self._write_lock:
            cur = await self.conn.execute(
                "DELETE FROM responsibles WHERE region_code = ?", (code,)
            )
            await self.conn.commit()
        return cur.rowcount > 0

    async def list_responsibles(self) -> dict[str, Responsible]:
        async with self.conn.execute(
            "SELECT r.region_code, r.user_id, r.set_at, "
            "COALESCE(s.name, 'ID ' || r.user_id) AS name "
            "FROM responsibles r LEFT JOIN staff s ON s.user_id = r.user_id"
        ) as cur:
            return {
                r["region_code"]: Responsible(
                    r["region_code"], r["user_id"], r["name"],
                    datetime.fromisoformat(r["set_at"]),
                )
                for r in await cur.fetchall()
            }

    async def staff_names(self) -> dict[int, str]:
        async with self.conn.execute("SELECT user_id, name FROM staff") as cur:
            return {r["user_id"]: r["name"] for r in await cur.fetchall()}

    # --- reports -------------------------------------------------------------
    async def appeals_between(self, start: datetime, end: datetime) -> list[AppealRow]:
        """Appeals received in [start, end)."""
        async with self.conn.execute(
            "SELECT region, district, assigned_to, created_at, closed_at, status, due_at "
            "FROM appeals WHERE created_at >= ? AND created_at < ? ORDER BY id",
            (_iso(start), _iso(end)),
        ) as cur:
            return [
                AppealRow(
                    r["region"], r["district"], r["assigned_to"],
                    datetime.fromisoformat(r["created_at"]), _dt(r["closed_at"]),
                    r["status"], _dt(r["due_at"]),
                )
                for r in await cur.fetchall()
            ]

    # --- access control ----------------------------------------------------------
    async def _event(self, user_id: int, action: str, role: str | None, by: int | None) -> None:
        """Audit row; the caller holds the write lock and commits."""
        await self.conn.execute(
            "INSERT INTO role_events (user_id, action, role, by_user, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, action, role, by, utcnow().isoformat()),
        )

    async def get_role(self, user_id: int) -> StaffRole | None:
        async with self.conn.execute(
            "SELECT * FROM roles WHERE user_id = ?", (user_id,)
        ) as cur:
            r = await cur.fetchone()
        return _staff_role(r) if r else None

    async def list_roles(self) -> list[StaffRole]:
        async with self.conn.execute(
            "SELECT * FROM roles ORDER BY "
            "CASE role WHEN 'super' THEN 0 WHEN 'operator' THEN 1 ELSE 2 END, granted_at"
        ) as cur:
            return [_staff_role(r) for r in await cur.fetchall()]

    async def get_access_request(self, user_id: int) -> AccessRequest | None:
        async with self.conn.execute(
            "SELECT * FROM access_requests WHERE user_id = ?", (user_id,)
        ) as cur:
            r = await cur.fetchone()
        return _access_request(r) if r else None

    async def pending_requests(self) -> list[AccessRequest]:
        async with self.conn.execute(
            "SELECT * FROM access_requests WHERE status = 'pending' ORDER BY requested_at"
        ) as cur:
            return [_access_request(r) for r in await cur.fetchall()]

    async def add_access_request(self, user_id: int, name: str, username: str | None) -> bool:
        """Save a waiting request. False if one is already waiting (double /admin)."""
        async with self._write_lock:
            cur = await self.conn.execute(
                "INSERT INTO access_requests (user_id, name, username, requested_at, status) "
                "VALUES (?, ?, ?, ?, 'pending') ON CONFLICT (user_id) DO UPDATE SET "
                "name = excluded.name, username = excluded.username, "
                "requested_at = excluded.requested_at, status = 'pending', decided_at = NULL "
                "WHERE access_requests.status <> 'pending'",
                (user_id, name, username, utcnow().isoformat()),
            )
            if cur.rowcount:
                await self._event(user_id, "request", None, user_id)
            await self.conn.commit()
        return cur.rowcount > 0

    async def grant_request(self, user_id: int, role: str, by: int) -> AccessRequest | None:
        """Approve a waiting request with `role`. None if it was already decided."""
        if role not in ROLES:
            raise ValueError(f"Unknown role: {role}")
        async with self._write_lock:
            try:
                async with self.conn.execute(
                    "SELECT * FROM access_requests WHERE user_id = ? AND status = 'pending'",
                    (user_id,),
                ) as cur:
                    row = await cur.fetchone()
                if row is None:
                    return None
                request = _access_request(row)
                await self.conn.execute(
                    "INSERT INTO roles (user_id, role, name, granted_by, granted_at) "
                    "VALUES (?, ?, ?, ?, ?) ON CONFLICT (user_id) DO UPDATE SET "
                    "role = excluded.role, name = excluded.name, "
                    "granted_by = excluded.granted_by, granted_at = excluded.granted_at",
                    (user_id, role, request.name, by, utcnow().isoformat()),
                )
                await self.conn.execute(
                    "DELETE FROM access_requests WHERE user_id = ?", (user_id,)
                )
                await self._event(user_id, "grant", role, by)
                await self.conn.commit()
            except Exception:
                await self.conn.rollback()
                raise
        return request

    async def reject_request(self, user_id: int, by: int) -> AccessRequest | None:
        """Reject a waiting request. None if it was already decided."""
        async with self._write_lock:
            cur = await self.conn.execute(
                "UPDATE access_requests SET status = 'rejected', decided_at = ? "
                "WHERE user_id = ? AND status = 'pending'",
                (utcnow().isoformat(), user_id),
            )
            if cur.rowcount:
                await self._event(user_id, "reject", None, by)
            await self.conn.commit()
        if not cur.rowcount:
            return None
        return await self.get_access_request(user_id)

    async def change_role(self, user_id: int, by: int) -> StaffRole | None:
        """Operator <-> super admin. The new role is worked out from the stored one."""
        async with self._write_lock:
            cur = await self.conn.execute(
                "UPDATE roles SET role = CASE role WHEN 'operator' THEN 'super' ELSE 'operator' END, "
                "granted_by = ?, granted_at = ? WHERE user_id = ? AND role IN ('operator','super')",
                (by, utcnow().isoformat(), user_id),
            )
            if not cur.rowcount:
                await self.conn.commit()
                return None
            async with self.conn.execute(
                "SELECT * FROM roles WHERE user_id = ?", (user_id,)
            ) as c:
                updated = _staff_role(await c.fetchone())
            await self._event(user_id, "change", updated.role, by)
            await self.conn.commit()
        return updated

    async def remove_role(
        self, user_id: int, by: int, only: Collection[str] | None = None
    ) -> StaffRole | None:
        """Take the role away. Returns what was removed, None if there was nothing.

        With `only`, the role is removed just when it is one of those (checked under
        the write lock, so a role changed in the meantime is left alone).
        """
        async with self._write_lock:
            async with self.conn.execute(
                "SELECT * FROM roles WHERE user_id = ?", (user_id,)
            ) as cur:
                row = await cur.fetchone()
            if row is None:
                return None
            removed = _staff_role(row)
            if only is not None and removed.role not in only:
                return None
            await self.conn.execute("DELETE FROM roles WHERE user_id = ?", (user_id,))
            await self._event(user_id, "remove", removed.role, by)
            await self.conn.commit()
        return removed

    async def role_events(self, user_id: int) -> list[tuple[str, str | None, int | None]]:
        async with self.conn.execute(
            "SELECT action, role, by_user FROM role_events WHERE user_id = ? ORDER BY id",
            (user_id,),
        ) as cur:
            return [(r["action"], r["role"], r["by_user"]) for r in await cur.fetchall()]

    # --- settings -------------------------------------------------------------
    async def get_setting(self, key: str) -> str | None:
        async with self.conn.execute(
            "SELECT value FROM bot_settings WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
            return row["value"] if row else None

    async def set_setting(self, key: str, value: str) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "INSERT INTO bot_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            await self.conn.commit()


ROLES = ("operator", "super", "viewer")


def _staff_role(r) -> StaffRole:
    return StaffRole(
        r["user_id"], r["role"], r["name"], r["granted_by"],
        datetime.fromisoformat(r["granted_at"]),
    )


def _access_request(r) -> AccessRequest:
    return AccessRequest(
        r["user_id"], r["name"], r["username"], datetime.fromisoformat(r["requested_at"]),
        r["status"], _dt(r["decided_at"]),
    )


def _iso(moment: datetime) -> str:
    """Same format as stored timestamps (UTC, seconds, +00:00), so strings compare."""
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat()
