"""Formatting appeals and delivering them to the control group.

Security notes:
- All user input is HTML-escaped before being placed in HTML messages.
- Attachments are re-sent by file_id (never forwarded), so Telegram does not
  attach a "Forwarded from <user>" header that would de-anonymise the sender.
"""
import logging
from html import escape
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.types import InputMediaPhoto, InputMediaVideo, ReplyParameters

from bot import texts
from bot.config import Config
from bot.db import Appeal, Attachment, Database
from bot.keyboards import status_kb

log = logging.getLogger(__name__)

ALBUM_KINDS = {"photo", "video"}
CAPTION_LIMIT = 1024


def local_time(appeal: Appeal, tz: str) -> str:
    return appeal.created_at.astimezone(ZoneInfo(tz)).strftime("%d.%m.%Y %H:%M")


def format_group_message(
    appeal: Appeal, files: int, tz: str, changed_by: str | None = None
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


def _caption(att: Attachment, number: str) -> str:
    base = f"№{number}"
    if att.caption:
        base += "\n" + escape(att.caption)
    return base[:CAPTION_LIMIT]


async def send_attachments(
    bot: Bot, chat_id: int, reply_to: int, number: str, attachments: list[Attachment]
) -> None:
    reply = ReplyParameters(message_id=reply_to, allow_sending_without_reply=True)
    album = [a for a in attachments if a.kind in ALBUM_KINDS]
    others = [a for a in attachments if a.kind not in ALBUM_KINDS]

    # Photos/videos as albums (Telegram allows 2..10 items per album).
    for i in range(0, len(album), 10):
        chunk = album[i : i + 10]
        if len(chunk) == 1:
            others.insert(0, chunk[0])
            continue
        media = [
            (InputMediaPhoto if a.kind == "photo" else InputMediaVideo)(
                media=a.file_id, caption=_caption(a, number)
            )
            for a in chunk
        ]
        await bot.send_media_group(chat_id, media=media, reply_parameters=reply)

    for a in others:
        cap = _caption(a, number)
        if a.kind == "photo":
            await bot.send_photo(chat_id, a.file_id, caption=cap, reply_parameters=reply)
        elif a.kind == "video":
            await bot.send_video(chat_id, a.file_id, caption=cap, reply_parameters=reply)
        elif a.kind == "document":
            await bot.send_document(chat_id, a.file_id, caption=cap, reply_parameters=reply)
        elif a.kind == "voice":
            await bot.send_voice(chat_id, a.file_id, caption=cap, reply_parameters=reply)
        elif a.kind == "audio":
            await bot.send_audio(chat_id, a.file_id, caption=cap, reply_parameters=reply)
        elif a.kind == "video_note":
            await bot.send_video_note(chat_id, a.file_id, reply_parameters=reply)


async def deliver(bot: Bot, config: Config, db: Database, appeal: Appeal) -> None:
    """Post the appeal to the control group. Idempotent on the header message."""
    attachments = await db.get_attachments(appeal.id)
    header = await bot.send_message(
        config.admin_group_id,
        format_group_message(appeal, len(attachments), config.timezone),
        reply_markup=status_kb(appeal.id, appeal.status),
    )
    # Mark as delivered right after the header so a retry never duplicates it.
    await db.set_group_message(appeal.id, header.message_id)
    try:
        await send_attachments(
            bot, config.admin_group_id, header.message_id, appeal.number, attachments
        )
    except Exception:
        log.exception("Failed to deliver attachments of appeal %s", appeal.id)
        await bot.send_message(
            config.admin_group_id,
            f"⚠️ №{appeal.number}: ilovalarning bir qismini yuborib bo'lmadi.",
            reply_parameters=ReplyParameters(message_id=header.message_id),
        )


async def deliver_pending(bot: Bot, config: Config, db: Database) -> None:
    """Retry appeals that were saved but never reached the group (e.g. network error)."""
    for appeal in await db.list_undelivered():
        try:
            await deliver(bot, config, db, appeal)
            log.info("Delivered pending appeal %s", appeal.id)
        except Exception:
            log.exception("Pending appeal %s still undelivered", appeal.id)
