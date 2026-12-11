"""Local copies of attachments, with a SHA-256 hash recorded on receipt.

Pilot mode (standard cloud Bot API): Telegram lets a bot download files only up to
20 MB. Such files are saved under FILES_DIR and hashed while they download. Larger
files (mostly long videos) are kept as file_id only (store_status 'remote'): they
have no local copy and no hash until a Local Bot API server is added after the pilot.

A file is never lost silently: if the disk is full, DiskFullError is raised so the
caller can ask the citizen to try again later and alert the admins.
"""
import errno
import hashlib
import logging
import os
import shutil
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest

from bot.config import Config
from bot.db import STORE_MAX_ATTEMPTS, Attachment, Database

log = logging.getLogger(__name__)

# Bot API getFile limit.
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
DOWNLOAD_TIMEOUT_SEC = 120
_DISK_FULL_ERRNOS = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}


class DiskFullError(Exception):
    """Not enough free disk space to save a file."""


class FileTooLargeError(Exception):
    """The file is over the Bot API download limit (kept as file_id only)."""


@dataclass(frozen=True)
class StoredFile:
    path: str
    sha256: str
    size: int


class _HashingWriter:
    """File-like sink that hashes the bytes as they are written."""

    def __init__(self, fh):
        self._fh = fh
        self.hash = hashlib.sha256()
        self.size = 0

    def write(self, chunk: bytes) -> int:
        self.hash.update(chunk)
        self.size += len(chunk)
        return self._fh.write(chunk)

    def flush(self) -> None:
        self._fh.flush()


def existing_parent(path: str | Path) -> Path:
    """`path`, or its closest existing parent (disk_usage needs a real path)."""
    p = Path(path).resolve()
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def free_bytes(path: str | Path) -> int:
    return shutil.disk_usage(existing_parent(path)).free


def is_disk_full(exc: BaseException) -> bool:
    return isinstance(exc, OSError) and exc.errno in _DISK_FULL_ERRNOS


async def store_file(bot: Bot, config: Config, file_id: str) -> StoredFile:
    """Download one file into FILES_DIR/<YYYY-MM>/ and hash it on the way.

    Raises FileTooLargeError, DiskFullError, or the original error for anything else
    (network, Telegram). A partial file is never left behind.
    """
    try:
        file = await bot.get_file(file_id)
    except TelegramBadRequest as exc:
        if "too big" in str(exc).lower():
            raise FileTooLargeError(file_id) from exc
        raise
    if file.file_size and file.file_size > MAX_DOWNLOAD_BYTES:
        raise FileTooLargeError(file_id)

    reserve = config.disk_min_free_mb * 1024 * 1024
    if free_bytes(config.files_dir) - (file.file_size or 0) < reserve:
        raise DiskFullError(f"less than {config.disk_min_free_mb} MB would stay free")

    folder = Path(config.files_dir) / datetime.now(timezone.utc).strftime("%Y-%m")
    suffix = PurePosixPath(file.file_path or "").suffix[:10]
    final = folder / f"{uuid.uuid4().hex}{suffix}"
    part = final.with_name(final.name + ".part")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open(part, "wb") as fh:
            sink = _HashingWriter(fh)
            await bot.download_file(
                file.file_path, destination=sink, timeout=DOWNLOAD_TIMEOUT_SEC, seek=False
            )
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(part, final)
    except BaseException as exc:
        part.unlink(missing_ok=True)
        if is_disk_full(exc):
            raise DiskFullError(str(exc)) from exc
        raise
    return StoredFile(path=str(final), sha256=sink.hash.hexdigest(), size=sink.size)


def _remote(a: Attachment) -> Attachment:
    return replace(a, store_status="remote", local_path=None, sha256=None)


async def store_attachments(bot: Bot, config: Config, items: list[Attachment]) -> list[Attachment]:
    """Download and hash every attachment that fits the 20 MB limit.

    Returns the attachments with storage fields filled in. A failed download (network,
    Telegram) leaves the file 'pending' for the background job: its file_id is kept,
    so nothing is lost. On DiskFullError the files saved in this call are removed and
    the error is raised, so the caller can ask the citizen to try again later.
    """
    out: list[Attachment] = []
    try:
        for a in items:
            if a.file_size and a.file_size > MAX_DOWNLOAD_BYTES:
                out.append(_remote(a))
                continue
            try:
                stored = await store_file(bot, config, a.file_id)
            except FileTooLargeError:
                out.append(_remote(a))
            except DiskFullError:
                raise
            except Exception:
                log.warning(
                    "Could not download a %s attachment; will retry later", a.kind, exc_info=True
                )
                out.append(replace(a, store_status="pending"))
            else:
                out.append(
                    replace(
                        a,
                        store_status="stored",
                        local_path=stored.path,
                        sha256=stored.sha256,
                        file_size=stored.size,
                    )
                )
    except DiskFullError:
        for a in out:
            if a.local_path:
                Path(a.local_path).unlink(missing_ok=True)
        raise
    return out


async def store_pending(bot: Bot, config: Config, db: Database) -> int:
    """Background job: download files still 'pending' (attachments and conversation).

    Returns how many were stored. Raises DiskFullError (nothing is marked failed then:
    they are retried once there is room).
    """
    stored = 0
    for row in await db.list_pending_attachments():
        try:
            f = await store_file(bot, config, row.attachment.file_id)
        except FileTooLargeError:
            await db.update_attachment_storage(row.id, store_status="remote", table=row.table)
        except DiskFullError:
            raise
        except Exception:
            gave_up = row.attempts + 1 >= STORE_MAX_ATTEMPTS
            log.warning(
                "Download of attachment %s failed (attempt %s)%s",
                row.id, row.attempts + 1, ", giving up" if gave_up else "",
            )
            await db.update_attachment_storage(
                row.id,
                store_status="failed" if gave_up else "pending",
                failed_attempt=True,
                table=row.table,
            )
        else:
            await db.update_attachment_storage(
                row.id,
                store_status="stored",
                local_path=f.path,
                sha256=f.sha256,
                file_size=f.size,
                table=row.table,
            )
            stored += 1
    return stored


def remove_local(a: Attachment | None) -> None:
    """Delete a local copy that no database row will point to."""
    if a is not None and a.local_path:
        Path(a.local_path).unlink(missing_ok=True)
