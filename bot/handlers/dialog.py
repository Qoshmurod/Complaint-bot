"""Two-way messaging between the control group and the citizen, through the bot.

- An operator replies (in ADMIN_GROUP_ID) to an appeal's header, or to any message of
  that appeal's conversation. The bot sends it to the citizen as "№N bo'yicha javob",
  from the bot, never with the operator's name.
- The citizen replies to that bot message. The bot posts it in the group under the
  appeal header, with no sender identity. A citizen message sent without Reply gets a
  question: which open appeal is it about (or start a new appeal).
- An operator reply starting with #note is stored as an internal note, never sent.
- A citizen reply moves an appeal from "info_needed" back to "in_progress".
- "Write about this appeal" (My appeals) opens a write mode: every message goes to
  that appeal, with the same limits, until the citizen presses "Tugatish".

Files in both directions (and in notes) follow the attachment rules: up to 20 MB they
are saved to FILES_DIR with a SHA-256 hash before anything is sent; larger files keep
their file_id only. If the disk is full, nothing is sent and the sender is asked to
try again later.

Anonymity rules match delivery.py: everything is re-sent by file_id (never forwarded),
and documents/audio of anonymous appeals are re-uploaded under a neutral name.
Operator documents/audio are always renamed, so the operator's file name never leaks.
"""
import asyncio
import logging
import re
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import timedelta
from html import escape, unescape
from zoneinfo import ZoneInfo

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReactionTypeEmoji, ReplyParameters

from bot import texts
from bot.config import Config
from bot.db import Appeal, Attachment, Database
from bot.handlers.appeal import begin_appeal, extract_attachment
from bot.states import AppealForm, DialogWrite
from bot.keyboards import (
    DialogPickCb,
    WriteCb,
    dialog_pick_kb,
    main_menu_kb,
    status_kb,
    write_kb,
)
from bot.services import access
from bot.services.delivery import (
    CAPTION_LIMIT,
    MAX_DOWNLOAD_BYTES,
    RENAME_KINDS,
    _send_one,
    format_group_message,
)
from bot.services.disk import DiskMonitor
from bot.services.storage import DiskFullError, remove_local, store_attachments

log = logging.getLogger(__name__)
router = Router(name="dialog")
# Included last in the dispatcher: private messages nothing else handled.
fallback_router = Router(name="dialog_fallback")

# Room is left for the "№N" header and the reply hint inside Telegram's 4096 limit.
TEXT_MAX = 3500
GROUP_TYPES = {"group", "supergroup"}

# Messages sent without Reply wait this long for the citizen to pick an appeal.
PENDING_TTL_SEC = 3600
PENDING_MAX = 10

# Albums arrive as several concurrent updates: serialise per citizen so the daily
# limit check and the "sent" notice stay correct.
_locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
_last_album: dict[int, str | None] = {}


@dataclass(frozen=True)
class Outgoing:
    """One citizen message on its way to the control group."""

    text: str | None
    att: Attachment | None
    user_message_id: int
    file_size: int = 0

    @classmethod
    def from_message(cls, m: Message) -> "Outgoing | None":
        text = m.text
        att = None if text is not None else extract_attachment(m)
        if text is None and att is None:
            return None
        return cls(text, att, m.message_id, _file_size(m))

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "att": asdict(self.att) if self.att else None,
            "user_message_id": self.user_message_id,
            "file_size": self.file_size,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Outgoing":
        att = Attachment(**d["att"]) if d.get("att") else None
        return cls(d.get("text"), att, d["user_message_id"], d.get("file_size", 0))


def _visible_len(html: str) -> int:
    """Length of an HTML message as Telegram counts it (tags removed, UTF-16 units)."""
    plain = unescape(re.sub(r"<[^>]+>", "", html))
    return len(plain.encode("utf-16-le")) // 2


def _file_size(m: Message) -> int:
    obj = m.document or m.audio
    return (obj.file_size or 0) if obj else 0


def _compose(header: str, body: str | None, footer: str = "") -> str:
    parts = [header]
    if body:
        parts.append(escape(body))
    if footer:
        parts.append(footer)
    return "\n\n".join(parts)


def _too_long(header: str, footer: str, body: str | None, limit: int) -> tuple[int, int] | None:
    """(length, max) if `body` does not fit into `limit` next to header/footer, else None."""
    if not body:
        return None
    room = limit - _visible_len(_compose(header, None, footer)) - 4
    size = len(body.encode("utf-16-le")) // 2
    return (size, room) if size > room else None


def _reply_to(message_id: int | None) -> ReplyParameters | None:
    if message_id is None:
        return None
    return ReplyParameters(message_id=message_id, allow_sending_without_reply=True)


async def _send_content(
    bot: Bot,
    chat_id: int,
    header: str,
    footer: str,
    text: str | None,
    att: Attachment | None,
    reply: ReplyParameters | None,
    stem: str | None,
) -> tuple[Message, list[int]]:
    """Send text or a file with a header. Returns the main message and any extra ids."""
    if att is None:
        sent = await bot.send_message(
            chat_id, _compose(header, text, footer), reply_parameters=reply
        )
        return sent, []
    if att.kind == "video_note":
        # Video notes take no caption: send the header first, the note as its reply.
        label = await bot.send_message(chat_id, _compose(header, None, footer), reply_parameters=reply)
        sent = await _send_one(bot, chat_id, att, "", _reply_to(label.message_id), stem)
        return sent, [label.message_id]
    caption = _compose(header, att.caption, footer)
    sent = await _send_one(bot, chat_id, att, caption, reply, stem)
    return sent, []


# --- filters ----------------------------------------------------------------
def _is_note(message: Message) -> bool:
    content = (message.text or message.caption or "").lstrip().lower()
    return content.startswith(texts.INTERNAL_NOTE_PREFIX)


async def operator_reply(message: Message, config: Config, db: Database) -> dict | bool:
    """Match an operator's reply in the control group to an appeal."""
    if message.chat.id != config.admin_group_id or message.reply_to_message is None:
        return False
    sender = message.from_user
    # Other bots are ignored; anonymous group admins post as the group itself.
    anonymous_admin = message.sender_chat is not None and message.sender_chat.id == message.chat.id
    if sender is None or (sender.is_bot and not anonymous_admin):
        return False
    if message.text and message.text.startswith("/"):
        return False  # commands (e.g. /id) keep working
    appeal = await db.find_appeal_by_group_message(
        message.chat.id, message.reply_to_message.message_id
    )
    return {"dialog_appeal": appeal} if appeal else False


async def citizen_reply(message: Message, db: Database) -> dict | bool:
    """Match a citizen's reply in private chat to one of their appeals."""
    if message.reply_to_message is None or message.from_user is None:
        return False
    appeal = await db.find_appeal_by_user_message(
        message.from_user.id, message.reply_to_message.message_id
    )
    return {"dialog_appeal": appeal} if appeal else False


# --- operator -> citizen ----------------------------------------------------
@router.message(F.chat.type.in_(GROUP_TYPES), F.reply_to_message, operator_reply)
async def on_operator_reply(
    message: Message,
    dialog_appeal: Appeal,
    db: Database,
    bot: Bot,
    config: Config,
    disk: DiskMonitor,
) -> None:
    appeal = dialog_appeal
    # Role check before anything else: a reply from someone without a role is never
    # forwarded to the citizen (and not stored as a note either).
    denial = await access.group_message_denial(message, db, config)
    if denial is not None:
        log.warning(
            "Reply on appeal %s refused for %s",
            appeal.id, message.from_user.id if message.from_user else None,
        )
        await message.reply(denial)
        return
    here = _reply_to(message.message_id)
    text = message.text
    att = None if text is not None else extract_attachment(message)
    staff_id = None if message.from_user.is_bot else message.from_user.id

    if _is_note(message):
        try:
            att = await _store(bot, config, att)
        except DiskFullError:
            await message.reply(texts.DIALOG_OP_DISK_FULL)
            await disk.alert_full(bot)
            return
        # Internal note: kept for the record and linked to the appeal, never sent.
        await db.add_dialog_message(
            appeal_id=appeal.id,
            direction="note",
            kind="text" if att is None else att.kind,
            text=text if att is None else att.caption,
            file_id=None if att is None else att.file_id,
            group_message_id=message.message_id,
            user_message_id=None,
            refs=[(message.chat.id, message.message_id)],
            staff_id=staff_id,
            stored=att,
        )
        await _react(bot, message, "✍")
        return

    if text is None and att is None:
        await message.reply(texts.DIALOG_OP_UNSUPPORTED)
        return

    header = texts.DIALOG_TO_USER.format(number=appeal.number)
    footer = texts.DIALOG_REPLY_HINT
    limit = TEXT_MAX if att is None else CAPTION_LIMIT
    over = _too_long(header, footer, text if att is None else att.caption, limit)
    if over:
        await message.reply(texts.DIALOG_OP_TOO_LONG.format(len=over[0], max=over[1]))
        return
    if att is not None and att.kind in RENAME_KINDS and _file_size(message) > MAX_DOWNLOAD_BYTES:
        await message.reply(texts.DIALOG_OP_FILE_TOO_BIG)
        return

    try:
        att = await _store(bot, config, att)
    except DiskFullError:
        await message.reply(texts.DIALOG_OP_DISK_FULL)
        await disk.alert_full(bot)
        return
    try:
        sent, extra = await _send_content(
            bot, appeal.user_id, header, footer, text, att, None, stem=f"javob_{appeal.number}"
        )
    except (TelegramAPIError, ValueError):
        log.warning("Could not send operator reply for appeal %s to the citizen", appeal.id)
        remove_local(att)
        await message.reply(texts.DIALOG_USER_UNREACHABLE.format(number=appeal.number))
        return

    await db.add_dialog_message(
        appeal_id=appeal.id,
        direction="to_user",
        kind="text" if att is None else att.kind,
        text=text if att is None else att.caption,
        file_id=None if att is None else att.file_id,
        group_message_id=message.message_id,
        user_message_id=sent.message_id,
        refs=[(message.chat.id, message.message_id), (appeal.user_id, sent.message_id)]
        + [(appeal.user_id, mid) for mid in extra],
        staff_id=staff_id,
        stored=att,
    )
    log.info("Operator reply for appeal %s delivered (by %s)", appeal.id, staff_id)
    # Quiet confirmation for the operators instead of an extra message.
    if not await _react(bot, message, "👍"):
        await bot.send_message(message.chat.id, "✅", reply_parameters=here)


async def _store(bot: Bot, config: Config, att: Attachment | None) -> Attachment | None:
    """Save the file (up to 20 MB) with its SHA-256. Raises DiskFullError."""
    if att is None:
        return None
    (stored,) = await store_attachments(bot, config, [att])
    return stored


async def _react(bot: Bot, message: Message, emoji: str) -> bool:
    try:
        await bot.set_message_reaction(
            message.chat.id, message.message_id, reaction=[ReactionTypeEmoji(emoji=emoji)]
        )
        return True
    except TelegramAPIError:
        return False


# --- citizen -> operators ---------------------------------------------------
async def _resume_after_answer(bot: Bot, config: Config, db: Database, appeal: Appeal) -> None:
    """The citizen answered an "info needed" question: back to "in progress"."""
    updated = await db.set_status(appeal.id, "in_progress")
    if updated is None or updated.group_message_id is None:
        return
    files = len(await db.get_attachments(updated.id))
    try:
        await bot.edit_message_text(
            format_group_message(
                updated, files, config.timezone, changed_by=texts.STATUS_BY_CITIZEN
            ),
            chat_id=config.admin_group_id,
            message_id=updated.group_message_id,
            reply_markup=status_kb(updated.id, updated.status),
        )
    except TelegramAPIError:
        log.warning("Could not update the header of appeal %s", updated.id)


async def _post_to_group(
    bot: Bot,
    db: Database,
    config: Config,
    disk: DiskMonitor,
    uid: int,
    appeal_id: int,
    item: Outgoing,
) -> tuple[str, Appeal | None, str]:
    """Post one citizen message under its appeal.

    Returns (outcome, appeal, detail); outcome is "sent", "closed", "too_big",
    "limit" (detail: local time when writing is possible again), "disk_full" or "failed".
    """
    async with _locks[uid]:
        # Re-read: the status may have changed since the message was matched.
        appeal = await db.get_appeal(appeal_id)
        if appeal is None or appeal.user_id != uid:
            return "failed", None, ""
        if appeal.is_closed:
            return "closed", appeal, ""
        att = item.att
        if (
            appeal.is_anonymous
            and att is not None
            and att.kind in RENAME_KINDS
            and item.file_size > MAX_DOWNLOAD_BYTES
        ):
            return "too_big", appeal, ""
        count, oldest = await db.dialog_usage(appeal.id)
        if count >= config.dialog_daily_limit:
            until = (oldest or appeal.updated_at) + timedelta(hours=24)
            local = until.astimezone(ZoneInfo(config.timezone)).strftime("%d.%m.%Y %H:%M")
            return "limit", appeal, local

        try:
            att = await _store(bot, config, att)
        except DiskFullError:
            await disk.alert_full(bot)
            return "disk_full", appeal, ""

        header = texts.DIALOG_FROM_USER.format(number=appeal.number)
        stem = f"murojaat_{appeal.number}_xabar" if appeal.is_anonymous else None
        try:
            sent, extra = await _send_content(
                bot,
                config.admin_group_id,
                header,
                "",
                item.text,
                att,
                _reply_to(appeal.group_message_id),
                stem,
            )
        except (TelegramAPIError, ValueError):
            log.exception("Could not post citizen message for appeal %s", appeal.id)
            remove_local(att)
            return "failed", appeal, ""

        await db.add_dialog_message(
            appeal_id=appeal.id,
            direction="from_user",
            kind="text" if att is None else att.kind,
            text=item.text if att is None else att.caption,
            file_id=None if att is None else att.file_id,
            group_message_id=sent.message_id,
            user_message_id=item.user_message_id,
            refs=[(uid, item.user_message_id), (config.admin_group_id, sent.message_id)]
            + [(config.admin_group_id, mid) for mid in extra],
            stored=att,
        )
        if appeal.status == "info_needed":
            await _resume_after_answer(bot, config, db, appeal)
    log.info("Citizen message for appeal %s posted to the group", appeal.id)
    return "sent", appeal, ""


def _outcome_text(outcome: str, appeal: Appeal | None, detail: str, config: Config) -> str:
    if outcome == "closed":
        return texts.DIALOG_CLOSED.format(
            number=appeal.number, status=texts.STATUSES[appeal.status]
        )
    if outcome == "too_big":
        return texts.ANON_FILE_TOO_BIG
    if outcome == "disk_full":
        return texts.DIALOG_DISK_FULL
    if outcome == "limit":
        return texts.DIALOG_LIMIT.format(limit=config.dialog_daily_limit, time=detail)
    if outcome == "sent":
        return texts.DIALOG_SENT.format(number=appeal.number)
    return texts.SUBMIT_FAILED


def _new_appeal_kb():
    return dialog_pick_kb([])


def _too_long_text(item: Outgoing, number: str) -> str | None:
    header = texts.DIALOG_FROM_USER.format(number=number)
    limit = TEXT_MAX if item.att is None else CAPTION_LIMIT
    body = item.text if item.att is None else item.att.caption
    over = _too_long(header, "", body, limit)
    return texts.DIALOG_TOO_LONG.format(len=over[0], max=over[1]) if over else None


@router.message(F.chat.type == "private", F.reply_to_message, citizen_reply)
async def on_citizen_reply(
    message: Message,
    dialog_appeal: Appeal,
    db: Database,
    config: Config,
    bot: Bot,
    disk: DiskMonitor,
) -> None:
    uid = message.from_user.id
    item = Outgoing.from_message(message)
    if item is None:
        await message.answer(texts.DIALOG_UNSUPPORTED)
        return
    too_long = _too_long_text(item, dialog_appeal.number)
    if too_long:
        await message.answer(too_long)
        return

    outcome, appeal, detail = await _post_to_group(
        bot, db, config, disk, uid, dialog_appeal.id, item
    )
    # Answer once per album, not once per photo.
    album = message.media_group_id
    first_of_album = album is None or album != _last_album.get(uid)
    _last_album[uid] = album
    if first_of_album:
        await message.answer(
            _outcome_text(outcome, appeal, detail, config),
            reply_markup=_new_appeal_kb() if outcome == "closed" else None,
        )


# --- citizen message without Reply -------------------------------------------
@fallback_router.message(F.chat.type == "private", StateFilter(None))
async def on_unaddressed(
    message: Message, state: FSMContext, db: Database
) -> None:
    if message.from_user is None or (message.text or "").startswith("/"):
        return
    uid = message.from_user.id
    item = Outgoing.from_message(message)
    if item is None:
        await message.answer(texts.DIALOG_UNSUPPORTED)
        return
    open_appeals = await db.list_open_appeals(uid)
    if not open_appeals:
        await message.answer(texts.DIALOG_NO_OPEN, reply_markup=_new_appeal_kb())
        return

    async with _locks[uid]:
        data = await state.get_data()
        pending = list(data.get("dialog_pending", []))
        if time.time() - data.get("dialog_pending_at", 0) > PENDING_TTL_SEC:
            pending = []
        ask = not pending  # one question per batch (several texts, an album)
        if len(pending) < PENDING_MAX:
            pending.append(item.to_dict())
        await state.update_data(dialog_pending=pending, dialog_pending_at=time.time())
    if ask:
        rows = [
            (a.id, texts.DIALOG_PICK_ROW.format(number=a.number, status=texts.STATUSES[a.status]))
            for a in open_appeals
        ]
        await message.answer(texts.DIALOG_PICK, reply_markup=dialog_pick_kb(rows))


@router.callback_query(DialogPickCb.filter())
async def on_pick(
    call: CallbackQuery,
    callback_data: DialogPickCb,
    state: FSMContext,
    db: Database,
    config: Config,
    bot: Bot,
    disk: DiskMonitor,
) -> None:
    uid = call.from_user.id
    async with _locks[uid]:
        data = await state.get_data()
        pending = [Outgoing.from_dict(d) for d in data.get("dialog_pending", [])]
        await state.update_data(dialog_pending=[])
    if call.message is not None:
        await call.message.edit_reply_markup(reply_markup=None)

    if callback_data.appeal_id == 0:
        await call.answer()
        await begin_appeal(call.message, uid, state, db, config)
        return
    if not pending:
        await call.answer(texts.DIALOG_PICK_EXPIRED, show_alert=True)
        return

    appeal = await db.get_appeal(callback_data.appeal_id)
    if appeal is None or appeal.user_id != uid:
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    sent, notices = 0, []
    for item in pending:
        too_long = _too_long_text(item, appeal.number)
        if too_long:
            notices.append(too_long)
            continue
        outcome, appeal_now, detail = await _post_to_group(
            bot, db, config, disk, uid, appeal.id, item
        )
        if outcome == "sent":
            sent += 1
        else:
            notices.append(_outcome_text(outcome, appeal_now, detail, config))
            if outcome in ("closed", "limit", "disk_full"):
                break
    await call.answer()
    lines = []
    if sent:
        lines.append(texts.DIALOG_PICKED.format(number=appeal.number, count=sent))
    lines += list(dict.fromkeys(notices))
    await call.message.answer("\n\n".join(lines))


# --- "write about this appeal" from My appeals --------------------------------
# Texts that leave write mode to other handlers (menu buttons, commands).
_MENU_TEXTS = {texts.BTN_NEW, texts.BTN_MY, texts.BTN_HELP}


def _write_content(message: Message) -> bool:
    text = message.text or ""
    return not text.startswith("/") and text not in _MENU_TEXTS


@router.callback_query(WriteCb.filter())
async def on_write_start(
    call: CallbackQuery, callback_data: WriteCb, state: FSMContext, db: Database
) -> None:
    uid = call.from_user.id
    appeal = await db.get_appeal(callback_data.appeal_id)
    if appeal is None or appeal.user_id != uid:
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    if appeal.is_closed:
        await call.answer(
            texts.DIALOG_CLOSED.format(number=appeal.number, status=texts.STATUSES[appeal.status]),
            show_alert=True,
        )
        return
    current = await state.get_state()
    if current is not None and current.startswith(AppealForm.__full_group_name__):
        # Do not wipe a half-filled appeal form.
        await call.answer(texts.WRITE_BUSY, show_alert=True)
        return
    await state.set_state(DialogWrite.message)
    await state.update_data(write_appeal_id=appeal.id)
    await call.answer()
    if call.message is not None:
        await call.message.answer(
            texts.WRITE_PROMPT.format(number=appeal.number), reply_markup=write_kb()
        )


@router.message(F.chat.type == "private", DialogWrite.message, F.text == texts.BTN_WRITE_DONE)
@router.message(F.chat.type == "private", DialogWrite.message, F.text == texts.BTN_CANCEL)
@router.message(F.chat.type == "private", DialogWrite.message, Command("cancel"))
async def on_write_done(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.WRITE_DONE, reply_markup=main_menu_kb())


@router.message(F.chat.type == "private", DialogWrite.message, _write_content)
async def on_write_message(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
    bot: Bot,
    disk: DiskMonitor,
) -> None:
    uid = message.from_user.id
    appeal_id = (await state.get_data()).get("write_appeal_id")
    appeal = await db.get_appeal(appeal_id) if appeal_id else None
    if appeal is None or appeal.user_id != uid:
        await state.clear()
        await message.answer(texts.DIALOG_PICK_EXPIRED, reply_markup=main_menu_kb())
        return
    item = Outgoing.from_message(message)
    if item is None:
        await message.answer(texts.DIALOG_UNSUPPORTED)
        return
    too_long = _too_long_text(item, appeal.number)
    if too_long:
        await message.answer(too_long)
        return

    outcome, appeal_now, detail = await _post_to_group(
        bot, db, config, disk, uid, appeal.id, item
    )
    album = message.media_group_id
    first_of_album = album is None or album != _last_album.get(uid)
    _last_album[uid] = album
    if outcome == "closed":
        await state.clear()
    if not first_of_album:
        return
    answer = _outcome_text(outcome, appeal_now, detail, config)
    if outcome == "sent":
        answer += "\n" + texts.WRITE_MORE
    await message.answer(
        answer, reply_markup=main_menu_kb() if outcome == "closed" else None
    )
