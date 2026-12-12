"""Formatting appeals and delivering them to the control group.

Security notes:
- All user input is HTML-escaped before being placed in HTML messages.
- Attachments are re-sent by file_id (never forwarded), so Telegram does not
  attach a "Forwarded from <user>" header that would de-anonymise the sender.
"""
import logging
from html import escape
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.types import (
    BufferedInputFile,
    InputMediaPhoto,
    InputMediaVideo,
    Message,
    ReplyParameters,
)

from bot import texts
from bot.config import Config
from bot.db import Appeal, Attachment, Database
from bot.services.deadline import appeal_kb

log = logging.getLogger(__name__)

ALBUM_KINDS = {"photo", "video"}
CAPTION_LIMIT = 1024
# Kinds whose original file name / audio tags Telegram shows to the group.
RENAME_KINDS = {"document", "audio"}
# Bot API getFile limit: larger files cannot be downloaded and re-uploaded.
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024


def truncate_utf16(text: str, limit: int) -> str:
    """Cut text to `limit` UTF-16 code units (how Telegram counts length)."""
    if len(text.encode("utf-16-le")) // 2 <= limit:
        return text
    out, used = [], 0
    for ch in text:
        size = 2 if ord(ch) > 0xFFFF else 1
        if used + size > limit:
            break
        out.append(ch)
        used += size
    return "".join(out)


def local_time(appeal: Appeal, tz: str) -> str:
    return appeal.created_at.astimezone(ZoneInfo(tz)).strftime("%d.%m.%Y %H:%M")


def format_group_message(
    appeal: Appeal,
    files: int,
    tz: str,
    changed_by: str | None = None,
    deadline_days: int | None = None,
    extended_by: str | None = None,
) -> str:
    lines = [
        f"📨 <b>Murojaat №{appeal.number}</b>",
        "━━━━━━━━━━━━━━━",
        f"📍 <b>Hudud:</b> {escape(appeal.region)}, {escape(appeal.district)}",
        f"🔐 <b>Turi:</b> {texts.KIND_ANON if appeal.is_anonymous else texts.KIND_OPEN}",
    ]
    if not appeal.is_anonymous:
        lines.append(f"👤 <b>F.I.Sh.:</b> {escape(appeal.full_name or '—')}")
        lines.append(f"📞 <b>Telefon:</b> {escape(appeal.phone or 'ko‘rsatilmagan')}")
    lines += [
        f"🕒 <b>Sana/vaqt:</b> {local_time(appeal, tz)}",
    ]
    if deadline_days is not None:
        due = appeal.deadline(deadline_days).astimezone(ZoneInfo(tz)).strftime("%d.%m.%Y %H:%M")
        if appeal.is_extended:
            by = f", {escape(extended_by)}" if extended_by else ""
            lines.append(texts.DEADLINE_LINE_EXTENDED.format(date=due, by=by))
        else:
            lines.append(texts.DEADLINE_LINE.format(date=due))
    lines += [
        f"📎 <b>Ilovalar:</b> {files} ta",
        f"📌 <b>Holat:</b> {texts.STATUSES[appeal.status]}"
        + (f" <i>({escape(changed_by)})</i>" if changed_by else ""),
        "",
        "📝 <b>Murojaat matni:</b>",
        escape(appeal.body),
        "",
        f"#murojaat{appeal.number}",
    ]
    return "\n".join(lines)


async def group_header(
    db: Database, config: Config, appeal: Appeal, changed_by: str | None = None
) -> str:
    """The appeal's header in the control group, with its deadline."""
    files = len(await db.get_attachments(appeal.id))
    extended_by = None
    if appeal.extended_by is not None:
        role = await db.get_role(appeal.extended_by)
        extended_by = role.name if role else (await db.staff_names()).get(appeal.extended_by)
    return format_group_message(
        appeal, files, config.timezone, changed_by=changed_by,
        deadline_days=config.deadline_days, extended_by=extended_by,
    )


def _caption(att: Attachment, number: str) -> str:
    # Truncate the raw text first, then escape: cutting an escaped string could
    # split an HTML entity (e.g. "&am") and Telegram would reject the message.
    raw = f"№{number}"
    if att.caption:
        raw += "\n" + att.caption
    return escape(truncate_utf16(raw, CAPTION_LIMIT))


async def _neutral_file(bot: Bot, a: Attachment, stem: str) -> BufferedInputFile:
    """Wrap a file under a neutral name.

    Re-sending by file_id keeps the original file name (and audio title/performer),
    which can identify an anonymous sender. Only the extension is kept. The local
    copy is used when we have one; otherwise the file is downloaded again.
    """
    if a.local_path and Path(a.local_path).is_file():
        path = Path(a.local_path)
        return BufferedInputFile(path.read_bytes(), filename=f"{stem}{path.suffix[:10]}")
    file = await bot.get_file(a.file_id)
    if file.file_size and file.file_size > MAX_DOWNLOAD_BYTES:
        raise ValueError("file too large to anonymise")
    data = await bot.download_file(file.file_path)
    suffix = PurePosixPath(file.file_path or "").suffix[:10]
    return BufferedInputFile(data.read(), filename=f"{stem}{suffix}")


async def _send_one(
    bot: Bot,
    chat_id: int,
    a: Attachment,
    cap: str,
    reply: ReplyParameters | None,
    stem: str | None,
) -> Message:
    """Re-send one file by file_id (never forwarded). Returns the sent message."""
    if stem is not None and a.kind in RENAME_KINDS:
        # Sent as a plain document so Telegram shows only the neutral name.
        return await bot.send_document(
            chat_id,
            await _neutral_file(bot, a, stem),
            caption=cap,
            reply_parameters=reply,
            disable_content_type_detection=True,
        )
    elif a.kind == "photo":
        return await bot.send_photo(chat_id, a.file_id, caption=cap, reply_parameters=reply)
    elif a.kind == "video":
        return await bot.send_video(chat_id, a.file_id, caption=cap, reply_parameters=reply)
    elif a.kind == "document":
        return await bot.send_document(chat_id, a.file_id, caption=cap, reply_parameters=reply)
    elif a.kind == "voice":
        return await bot.send_voice(chat_id, a.file_id, caption=cap, reply_parameters=reply)
    elif a.kind == "audio":
        return await bot.send_audio(chat_id, a.file_id, caption=cap, reply_parameters=reply)
    elif a.kind == "video_note":
        return await bot.send_video_note(chat_id, a.file_id, reply_parameters=reply)


async def send_attachments(
    bot: Bot,
    chat_id: int,
    reply_to: int,
    number: str,
    attachments: list[Attachment],
    anonymous: bool = False,
) -> int:
    """Send attachments as replies to the header. Returns how many failed.

    A failure of one item never stops the others.
    """
    reply = ReplyParameters(message_id=reply_to, allow_sending_without_reply=True)
    album = [a for a in attachments if a.kind in ALBUM_KINDS]
    others = [a for a in attachments if a.kind not in ALBUM_KINDS]
    singles: list[Attachment] = []
    failed = 0

    # Photos/videos as albums (Telegram allows 2..10 items per album).
    for i in range(0, len(album), 10):
        chunk = album[i : i + 10]
        if len(chunk) == 1:
            singles.append(chunk[0])
            continue
        media = [
            (InputMediaPhoto if a.kind == "photo" else InputMediaVideo)(
                media=a.file_id, caption=_caption(a, number)
            )
            for a in chunk
        ]
        try:
            await bot.send_media_group(chat_id, media=media, reply_parameters=reply)
        except Exception:
            log.exception("Album of appeal %s failed, sending items one by one", number)
            singles.extend(chunk)

    for idx, a in enumerate(singles + others, start=1):
        stem = f"murojaat_{number}_{idx}" if anonymous else None
        try:
            await _send_one(bot, chat_id, a, _caption(a, number), reply, stem)
        except Exception:
            log.exception("Attachment %s of appeal %s failed", idx, number)
            failed += 1
    return failed


async def deliver(bot: Bot, config: Config, db: Database, appeal: Appeal) -> None:
    """Post the appeal to the control group. Idempotent on the header message."""
    attachments = await db.get_attachments(appeal.id)
    header = await bot.send_message(
        config.admin_group_id,
        format_group_message(appeal, len(attachments), config.timezone, deadline_days=config.deadline_days),
        reply_markup=appeal_kb(appeal, config),
    )
    # Mark as delivered right after the header so a retry never duplicates it.
    await db.set_group_message(appeal.id, header.message_id)
    try:
        failed = await send_attachments(
            bot,
            config.admin_group_id,
            header.message_id,
            appeal.number,
            attachments,
            anonymous=appeal.is_anonymous,
        )
    except Exception:
        log.exception("Failed to deliver attachments of appeal %s", appeal.id)
        failed = len(attachments)
    if failed:
        await bot.send_message(
            config.admin_group_id,
            f"⚠️ №{appeal.number}: {failed} ta ilovani yuborib bo'lmadi.",
            reply_parameters=ReplyParameters(
                message_id=header.message_id, allow_sending_without_reply=True
            ),
        )


async def deliver_pending(bot: Bot, config: Config, db: Database) -> None:
    """Retry appeals that were saved but never reached the group (e.g. network error)."""
    for appeal in await db.list_undelivered():
        try:
            await deliver(bot, config, db, appeal)
            log.info("Delivered pending appeal %s", appeal.id)
        except Exception:
            log.exception("Pending appeal %s still undelivered", appeal.id)
