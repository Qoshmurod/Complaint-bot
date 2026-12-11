"""Appeal submission flow (FSM)."""
import asyncio
import logging
import re
from collections import defaultdict
from html import escape
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove

from bot import texts
from bot.config import Config
from bot.db import Attachment, Database
from bot.keyboards import (
    ConfirmCb,
    DistrictCb,
    NavCb,
    RegionCb,
    TypeCb,
    attachments_kb,
    cancel_kb,
    confirm_kb,
    districts_kb,
    main_menu_kb,
    phone_kb,
    regions_kb,
    type_kb,
)
from bot.regions import district_name, region_name
from bot.services.delivery import MAX_DOWNLOAD_BYTES, RENAME_KINDS, deliver
from bot.services.disk import DiskMonitor
from bot.services.storage import DiskFullError, store_attachments
from bot.states import AppealForm

log = logging.getLogger(__name__)
router = Router(name="appeal")
router.message.filter(F.chat.type == "private")

BODY_MIN, BODY_MAX = 20, 3500
NAME_RE = re.compile(r"^[^\d<>@/\\]{3,100}$")
MEDIA = F.photo | F.video | F.document | F.voice | F.audio | F.video_note

# Albums arrive as several updates processed concurrently: serialise per user
# so read-modify-write on FSM data does not lose attachments.
_locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"[\s\-()]", "", raw)
    if re.fullmatch(r"\+?998\d{9}", digits):
        return "+" + digits.lstrip("+")
    if re.fullmatch(r"\d{9}", digits):
        return "+998" + digits
    return None


def extract_attachment(m: Message) -> Attachment | None:
    cap = m.caption
    if m.photo:
        obj, kind = m.photo[-1], "photo"
    elif m.video:
        obj, kind = m.video, "video"
    elif m.document:
        obj, kind = m.document, "document"
    elif m.voice:
        obj, kind = m.voice, "voice"
    elif m.audio:
        obj, kind = m.audio, "audio"
    elif m.video_note:
        obj, kind, cap = m.video_note, "video_note", None
    else:
        return None
    return Attachment(
        kind, obj.file_id, cap, file_unique_id=obj.file_unique_id, file_size=obj.file_size
    )


def _file_size(m: Message) -> int:
    obj = m.document or m.audio
    return (obj.file_size or 0) if obj else 0


# --- cancel (any state) ----------------------------------------------------
@router.message(Command("cancel"))
@router.message(F.text == texts.BTN_CANCEL)
async def cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.CANCELLED, reply_markup=main_menu_kb())


# --- start ------------------------------------------------------------------
@router.message(F.text == texts.BTN_NEW)
@router.message(Command("new"))
async def start_appeal(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    await begin_appeal(message, message.from_user.id, state, db, config)


async def begin_appeal(
    chat: Message, uid: int, state: FSMContext, db: Database, config: Config
) -> None:
    """Start the appeal form for `uid`, answering in `chat`'s private chat."""
    if not await db.has_consent(uid):
        await chat.answer(texts.CONSENT_REQUIRED)
        return
    if await db.count_recent(uid) >= config.daily_limit:
        await chat.answer(texts.DAILY_LIMIT.format(limit=config.daily_limit))
        return
    await state.clear()
    await state.set_state(AppealForm.region)
    await chat.answer(texts.FLOW_STARTED, reply_markup=cancel_kb())
    await chat.answer(texts.ASK_REGION, reply_markup=regions_kb())


# --- region / district / type (inline) --------------------------------------
@router.callback_query(AppealForm.region, RegionCb.filter())
async def on_region(call: CallbackQuery, callback_data: RegionCb, state: FSMContext) -> None:
    name = region_name(callback_data.code)
    if not name:
        await call.answer()
        return
    await state.update_data(region_code=callback_data.code, region=name)
    await state.set_state(AppealForm.district)
    await call.message.edit_text(
        texts.ASK_DISTRICT.format(region=escape(name)), reply_markup=districts_kb(callback_data.code)
    )
    await call.answer()


@router.callback_query(AppealForm.district, NavCb.filter(F.to == "regions"))
async def back_to_regions(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AppealForm.region)
    await call.message.edit_text(texts.ASK_REGION, reply_markup=regions_kb())
    await call.answer()


@router.callback_query(AppealForm.district, DistrictCb.filter())
async def on_district(call: CallbackQuery, callback_data: DistrictCb, state: FSMContext) -> None:
    name = district_name(callback_data.code, callback_data.idx)
    data = await state.get_data()
    if not name or data.get("region_code") != callback_data.code:
        await call.answer()
        return
    await state.update_data(district=name)
    await state.set_state(AppealForm.appeal_type)
    await call.message.edit_text(
        texts.ASK_TYPE.format(region=escape(data["region"]), district=escape(name)),
        reply_markup=type_kb(),
    )
    await call.answer()


@router.callback_query(AppealForm.appeal_type, NavCb.filter(F.to == "districts"))
async def back_to_districts(call: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await state.set_state(AppealForm.district)
    await call.message.edit_text(
        texts.ASK_DISTRICT.format(region=escape(data["region"])),
        reply_markup=districts_kb(data["region_code"]),
    )
    await call.answer()


@router.callback_query(AppealForm.appeal_type, TypeCb.filter())
async def on_type(
    call: CallbackQuery, callback_data: TypeCb, state: FSMContext, config: Config
) -> None:
    anonymous = callback_data.kind == "anon"
    data = await state.update_data(anonymous=anonymous)
    await call.message.edit_text(
        f"📍 <b>{escape(data['region'])}, {escape(data['district'])}</b>\n🔐 "
        + (texts.KIND_ANON if anonymous else texts.KIND_OPEN)
    )
    await call.answer()
    if anonymous:
        await state.set_state(AppealForm.body)
        await call.message.answer(
            texts.ASK_BODY.format(min=BODY_MIN) + texts.ANON_BODY_HINT, reply_markup=cancel_kb()
        )
    else:
        await state.set_state(AppealForm.full_name)
        await call.message.answer(texts.ASK_NAME, reply_markup=cancel_kb())


@router.message(StateFilter(AppealForm.region, AppealForm.district, AppealForm.appeal_type))
async def use_buttons(message: Message) -> None:
    await message.answer("Iltimos, yuqoridagi tugmalardan foydalaning.")


# --- open appeal: name & phone ---------------------------------------------
@router.message(AppealForm.full_name, F.text)
async def on_name(message: Message, state: FSMContext, config: Config) -> None:
    name = " ".join(message.text.split())
    if not NAME_RE.fullmatch(name):
        await message.answer(texts.BAD_NAME)
        return
    await state.update_data(full_name=name)
    await state.set_state(AppealForm.phone)
    prompt = texts.ASK_PHONE_REQUIRED if config.phone_required else texts.ASK_PHONE_OPTIONAL
    await message.answer(prompt, reply_markup=phone_kb(config.phone_required))


@router.message(AppealForm.full_name)
async def on_name_invalid(message: Message) -> None:
    await message.answer(texts.BAD_NAME)


@router.message(AppealForm.phone, F.contact)
async def on_contact(message: Message, state: FSMContext) -> None:
    # Reject contacts of other people: only the sender's own number is accepted.
    if message.contact.user_id != message.from_user.id:
        await message.answer(texts.FOREIGN_CONTACT)
        return
    phone = "+" + message.contact.phone_number.lstrip("+")
    await _to_body(message, state, phone)


@router.message(AppealForm.phone, F.text)
async def on_phone_text(message: Message, state: FSMContext, config: Config) -> None:
    if message.text == texts.BTN_SKIP and not config.phone_required:
        await _to_body(message, state, None)
        return
    phone = normalize_phone(message.text)
    if not phone:
        await message.answer(texts.BAD_PHONE)
        return
    await _to_body(message, state, phone)


async def _to_body(message: Message, state: FSMContext, phone: str | None) -> None:
    await state.update_data(phone=phone)
    await state.set_state(AppealForm.body)
    await message.answer(texts.ASK_BODY.format(min=BODY_MIN), reply_markup=cancel_kb())


# --- body -------------------------------------------------------------------
@router.message(AppealForm.body, F.text)
async def on_body(message: Message, state: FSMContext, config: Config) -> None:
    body = message.text.strip()
    if len(body) < BODY_MIN:
        await message.answer(texts.BODY_TOO_SHORT.format(len=len(body), min=BODY_MIN))
        return
    if len(body) > BODY_MAX:
        await message.answer(texts.BODY_TOO_LONG.format(len=len(body), max=BODY_MAX))
        return
    data = await state.update_data(body=body, attachments=[])
    await state.set_state(AppealForm.attachments)
    hint = texts.ANON_FILE_HINT if data.get("anonymous") else ""
    await message.answer(
        texts.ASK_ATTACHMENTS.format(max=config.max_attachments) + hint,
        reply_markup=attachments_kb(),
    )


@router.message(AppealForm.body)
async def on_body_invalid(message: Message) -> None:
    await message.answer(texts.BODY_NOT_TEXT)


# --- attachments ------------------------------------------------------------
@router.message(AppealForm.attachments, MEDIA)
async def on_attachment(message: Message, state: FSMContext, config: Config) -> None:
    att = extract_attachment(message)
    if att is None:
        return
    album = message.media_group_id
    async with _locks[message.from_user.id]:
        # The state filter ran before we got the lock: «Davom etish» may have been
        # pressed meanwhile. Re-check so late files never slip in after the preview.
        current = await state.get_state()
        if current != AppealForm.attachments.state:
            if current == AppealForm.confirm.state:
                data = await state.get_data()
                if album is None or album != data.get("late_album"):
                    await message.answer(texts.ATTACHMENT_TOO_LATE)
                await state.update_data(late_album=album)
            return
        data = await state.get_data()
        if (
            data.get("anonymous")
            and att.kind in RENAME_KINDS
            and _file_size(message) > MAX_DOWNLOAD_BYTES
        ):
            # Too big to re-upload under a neutral name, so the original file
            # name would reach the group.
            await message.answer(texts.ANON_FILE_TOO_BIG)
            return
        items: list[dict] = list(data.get("attachments", []))
        if len(items) >= config.max_attachments:
            # Warn once per album (or per single file), even if the album crossed
            # the limit part-way, so dropped files are never silent.
            if album is None or album != data.get("limit_album"):
                await message.answer(texts.ATTACHMENT_LIMIT.format(max=config.max_attachments))
            await state.update_data(limit_album=album, last_album=album)
            return
        items.append(
            {
                "kind": att.kind,
                "file_id": att.file_id,
                "caption": att.caption,
                "file_unique_id": att.file_unique_id,
                "file_size": att.file_size,
            }
        )
        # Reply once per album rather than once per item.
        notify = album is None or album != data.get("last_album")
        await state.update_data(attachments=items, last_album=album)
    if notify:
        await message.answer(
            texts.ATTACHMENT_ADDED.format(count=len(items), max=config.max_attachments)
        )


@router.message(AppealForm.attachments, F.text == texts.BTN_DONE)
async def on_attachments_done(message: Message, state: FSMContext) -> None:
    async with _locks[message.from_user.id]:
        if await state.get_state() != AppealForm.attachments.state:
            return
        data = await state.get_data()
        # Switch state inside the lock so queued album items see the new state.
        await state.set_state(AppealForm.confirm)
    anonymous = data["anonymous"]
    personal = ""
    if not anonymous:
        personal = (
            f"👤 {escape(data['full_name'])}\n📞 {escape(data.get('phone') or 'ko‘rsatilmagan')}\n"
        )
    body = data["body"]
    preview_body = body if len(body) <= 1500 else body[:1500] + "…"
    await message.answer("⏳", reply_markup=ReplyKeyboardRemove())
    await message.answer(
        texts.PREVIEW.format(
            region=escape(data["region"]),
            district=escape(data["district"]),
            kind=texts.KIND_ANON if anonymous else texts.KIND_OPEN,
            personal=personal,
            files=len(data.get("attachments", [])),
            body=escape(preview_body),
        ),
        reply_markup=confirm_kb(),
    )


@router.message(AppealForm.attachments)
async def on_attachment_other(message: Message) -> None:
    await message.answer(texts.ATTACHMENT_HINT)


# --- confirm ----------------------------------------------------------------
@router.callback_query(AppealForm.confirm, ConfirmCb.filter(F.action == "abort"))
async def on_abort(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.message.edit_reply_markup(reply_markup=None)
    await call.message.answer(texts.CANCELLED, reply_markup=main_menu_kb())
    await call.answer()


@router.callback_query(AppealForm.confirm, ConfirmCb.filter(F.action == "send"))
async def on_send(
    call: CallbackQuery,
    state: FSMContext,
    db: Database,
    config: Config,
    bot: Bot,
    disk: DiskMonitor,
) -> None:
    uid = call.from_user.id
    async with _locks[uid]:
        # Re-check state inside the lock to block double-clicks.
        if await state.get_state() != AppealForm.confirm.state:
            await call.answer()
            return
        data = await state.get_data()
        await state.clear()

    # Answer now: downloading files below can take a few seconds.
    await call.answer("⏳")
    await call.message.edit_reply_markup(reply_markup=None)
    if await db.count_recent(uid) >= config.daily_limit:
        await call.message.answer(
            texts.DAILY_LIMIT.format(limit=config.daily_limit), reply_markup=main_menu_kb()
        )
        return

    # Files up to 20 MB are saved to our server and hashed before the appeal is saved.
    attachments = [Attachment(**a) for a in data.get("attachments", [])]
    try:
        attachments = await store_attachments(bot, config, attachments)
    except DiskFullError:
        log.error("Disk full: attachments of a new appeal were not saved")
        # Nothing is lost: the form comes back so the citizen can press Yuborish later.
        await state.set_state(AppealForm.confirm)
        await state.set_data(data)
        await call.message.answer(texts.DISK_FULL_USER, reply_markup=confirm_kb())
        await disk.alert_full(bot)
        return

    try:
        appeal = await db.create_appeal(
            user_id=uid,
            is_anonymous=data["anonymous"],
            region=data["region"],
            district=data["district"],
            body=data["body"],
            full_name=data.get("full_name"),
            phone=data.get("phone"),
            attachments=attachments,
        )
    except Exception:
        log.exception("Failed to save appeal for user")
        for a in attachments:  # no row points to these copies
            if a.local_path:
                Path(a.local_path).unlink(missing_ok=True)
        await call.message.answer(texts.SUBMIT_FAILED, reply_markup=main_menu_kb())
        return

    try:
        await deliver(bot, config, db, appeal)
    except Exception:
        # Saved in DB; the background retry loop will deliver it later.
        log.exception("Delivery of appeal %s failed, will retry", appeal.id)

    await call.message.answer(
        texts.SUBMITTED.format(number=appeal.number, status=texts.STATUSES[appeal.status]),
        reply_markup=main_menu_kb(),
    )
