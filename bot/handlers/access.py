"""Access requests and the owner panel (private chat with the bot).

- /admin: a staff member asks the owner for access. The owner gets a message with
  👮 Operator / ⭐ Super admin / ❌ Reject buttons.
- /adminlar (or /admin sent by the owner): the owner's staff list with change-role and
  remove buttons, and waiting requests at the end.

Every button checks that the presser is the owner (OWNER_ID). Callback data carries
only the action and the target user id; the current role is read from the database.
"""
import logging
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, User

from bot import texts
from bot.config import Config
from bot.db import AccessRequest, Database, utcnow
from bot.keyboards import AccessCb, PanelCb, access_request_kb, confirm_remove_kb, staff_panel_kb
from bot.services import access

log = logging.getLogger(__name__)
router = Router(name="access")

REJECT_WAIT = timedelta(hours=24)
GRANT_ACTIONS = {"op": "operator", "super": "super", "view": "viewer"}


def _local(moment: datetime, config: Config) -> str:
    return moment.astimezone(ZoneInfo(config.timezone)).strftime("%d.%m.%Y %H:%M")


def _who(name: str, username: str | None) -> str:
    who = f"<b>{escape(name)}</b>"
    return f"{who} (@{escape(username)})" if username else who


def _name(user: User) -> str:
    return user.full_name or f"ID {user.id}"


# --- staff member: /admin ---------------------------------------------------------
@router.message(Command("admin"), F.chat.type == "private")
async def cmd_admin(
    message: Message, state: FSMContext, db: Database, config: Config, bot: Bot
) -> None:
    user = message.from_user
    if user is None:
        return
    if not access.enabled(config):
        await message.answer(texts.ACCESS_OFF)
        return
    if access.is_owner(config, user.id):
        await state.clear()
        await _send_panel(message, db, config)
        return

    role = await db.get_role(user.id)
    if role is not None:
        await message.answer(texts.ACCESS_HAS_ROLE.format(role=texts.ROLE_NAMES[role.role]))
        return
    previous = await db.get_access_request(user.id)
    if previous is not None and previous.status == "pending":
        await message.answer(texts.ACCESS_PENDING)
        return
    if previous is not None and previous.decided_at is not None:
        allowed_at = previous.decided_at + REJECT_WAIT
        if utcnow() < allowed_at:
            await message.answer(texts.ACCESS_TRY_LATER.format(time=_local(allowed_at, config)))
            return

    if not await db.add_access_request(user.id, _name(user), user.username):
        await message.answer(texts.ACCESS_PENDING)  # a parallel /admin got there first
        return
    log.info("Access request from %s", user.id)
    request = await db.get_access_request(user.id)
    if await _notify_owner(bot, config, request):
        await message.answer(texts.ACCESS_SENT)
    else:
        await message.answer(texts.ACCESS_OWNER_UNREACHABLE)


async def _notify_owner(bot: Bot, config: Config, request: AccessRequest) -> bool:
    template = texts.OWNER_REQUEST if request.username else texts.OWNER_REQUEST_NO_USERNAME
    text = template.format(
        name=escape(request.name), username=escape(request.username or ""), id=request.user_id
    )
    text += "\n" + texts.OWNER_REQUEST_TIME.format(time=_local(request.requested_at, config))
    try:
        await bot.send_message(config.owner_id, text, reply_markup=access_request_kb(request.user_id))
    except TelegramAPIError:
        # The request stays saved; the owner also sees it in /adminlar.
        log.exception("Could not send access request of %s to the owner", request.user_id)
        return False
    return True


# --- owner: deciding a request -------------------------------------------------------
async def _decide(
    bot: Bot, db: Database, config: Config, owner: User, uid: int, action: str
) -> str | None:
    """Grant or reject a waiting request. Returns the result line, None if already decided."""
    when = _local(utcnow(), config)
    by = escape(_name(owner))
    if action == "rej":
        request = await db.reject_request(uid, owner.id)
        if request is None:
            return None
        log.info("Access request of %s rejected by owner %s", uid, owner.id)
        notice = texts.ACCESS_REJECTED
        result = texts.OWNER_DECIDED_REJECT.format(by=by, time=when)
    else:
        role = GRANT_ACTIONS[action]
        request = await db.grant_request(uid, role, owner.id)
        if request is None:
            return None
        log.info("Role %s granted to %s by owner %s", role, uid, owner.id)
        notice = (
            texts.ACCESS_GRANTED_VIEWER if role == access.VIEWER
            else texts.ACCESS_GRANTED.format(role=texts.ROLE_NAMES[role])
        )
        result = texts.OWNER_DECIDED_GRANT.format(role=texts.ROLE_NAMES[role], by=by, time=when)
    await _tell(bot, uid, notice)
    return f"{_who(request.name, request.username)}: {result}"


async def _tell(bot: Bot, uid: int, text: str) -> None:
    try:
        await bot.send_message(uid, text)
    except TelegramAPIError:
        log.warning("Could not notify %s about a role change (bot blocked?)", uid)


async def _owner_only(call: CallbackQuery, config: Config) -> bool:
    if access.is_owner(config, call.from_user.id):
        return True
    log.warning("Owner button pressed by non-owner %s", call.from_user.id)
    await call.answer(texts.ACCESS_DENIED_POPUP, show_alert=True)
    return False


@router.callback_query(AccessCb.filter())
async def on_access_decision(
    call: CallbackQuery, callback_data: AccessCb, db: Database, config: Config, bot: Bot
) -> None:
    if not await _owner_only(call, config):
        return
    if callback_data.action not in {"rej", *GRANT_ACTIONS} or callback_data.uid == config.owner_id:
        await call.answer()
        return
    result = await _decide(bot, db, config, call.from_user, callback_data.uid, callback_data.action)
    if result is None:
        await call.answer(texts.ACCESS_ALREADY_DECIDED)
        return
    if call.message is not None:
        original = call.message.html_text if call.message.text else ""
        await call.message.edit_text(f"{original}\n\n{result}".strip(), reply_markup=None)
    await call.answer("✅")


# --- owner: panel ----------------------------------------------------------------------
async def _panel(db: Database, config: Config):
    staff = await db.list_roles()
    pending = await db.pending_requests()
    lines = [texts.PANEL_TITLE]
    if staff:
        for n, s in enumerate(staff, 1):
            lines.append(
                texts.PANEL_LINE.format(
                    n=n, name=escape(s.name), role=texts.ROLE_NAMES[s.role],
                    date=_local(s.granted_at, config), id=s.user_id,
                )
            )
        lines += ["", texts.PANEL_HELP]
    else:
        lines.append(texts.PANEL_EMPTY)
    if pending:
        lines += ["", texts.PANEL_PENDING_TITLE]
        for n, r in enumerate(pending, 1):
            lines.append(
                texts.PANEL_PENDING_LINE.format(
                    n=n, who=_who(r.name, r.username), id=r.user_id,
                    time=_local(r.requested_at, config),
                )
            )
    kb = staff_panel_kb([(s.user_id, s.role) for s in staff], [r.user_id for r in pending])
    return "\n".join(lines), kb


async def _send_panel(message: Message, db: Database, config: Config) -> None:
    text, kb = await _panel(db, config)
    await message.answer(text, reply_markup=kb)


async def _redraw(call: CallbackQuery, db: Database, config: Config, note: str = "") -> None:
    text, kb = await _panel(db, config)
    if note:
        text = f"{note}\n\n{text}"
    if call.message is not None:
        await call.message.edit_text(text, reply_markup=kb)


@router.message(Command("adminlar"), F.chat.type == "private")
async def cmd_staff(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    if not access.enabled(config):
        await message.answer(texts.ACCESS_OFF)
        return
    if not access.is_owner(config, message.from_user.id if message.from_user else None):
        await message.answer(texts.ACCESS_DENIED)
        return
    await state.clear()
    await _send_panel(message, db, config)


@router.callback_query(PanelCb.filter())
async def on_panel(
    call: CallbackQuery, callback_data: PanelCb, db: Database, config: Config, bot: Bot
) -> None:
    if not await _owner_only(call, config):
        return
    action, uid = callback_data.action, callback_data.uid
    if action == "back":
        await _redraw(call, db, config)
        await call.answer()
        return
    if uid == config.owner_id:
        await call.answer(texts.ACCESS_OWNER_SELF, show_alert=True)
        return

    if action in {"rej", *GRANT_ACTIONS}:
        result = await _decide(bot, db, config, call.from_user, uid, action)
        if result is None:
            await call.answer(texts.ACCESS_ALREADY_DECIDED)
            await _redraw(call, db, config)
            return
        await _redraw(call, db, config, note=result)
        await call.answer("✅")
        return

    if action == "chg":
        updated = await db.change_role(uid, call.from_user.id)
        if updated is None:
            await call.answer(texts.PANEL_NOT_FOUND, show_alert=True)
            await _redraw(call, db, config)
            return
        role = texts.ROLE_NAMES[updated.role]
        log.info("Role of %s changed to %s by owner %s", uid, updated.role, call.from_user.id)
        await _tell(bot, uid, texts.ACCESS_CHANGED.format(role=role))
        await _redraw(call, db, config, note=texts.PANEL_CHANGED.format(name=escape(updated.name), role=role))
        await call.answer("✅")
        return

    if action == "del":
        current = await db.get_role(uid)
        if current is None:
            await call.answer(texts.PANEL_NOT_FOUND, show_alert=True)
            await _redraw(call, db, config)
            return
        if call.message is not None:
            confirm = (
                texts.PANEL_CONFIRM_REMOVE_VIEWER if current.role == access.VIEWER
                else texts.PANEL_CONFIRM_REMOVE
            )
            await call.message.edit_text(
                confirm.format(
                    name=escape(current.name), role=texts.ROLE_NAMES[current.role]
                ),
                reply_markup=confirm_remove_kb(uid),
            )
        await call.answer()
        return

    if action == "yes":
        removed = await db.remove_role(uid, call.from_user.id)
        if removed is None:
            await call.answer(texts.PANEL_NOT_FOUND, show_alert=True)
            await _redraw(call, db, config)
            return
        log.info("Role %s of %s removed by owner %s", removed.role, uid, call.from_user.id)
        if removed.role == access.VIEWER:
            # Report viewers are not members of the control group.
            template = texts.PANEL_REMOVED_VIEWER
        else:
            kicked = await _remove_from_group(bot, config, uid)
            template = texts.PANEL_REMOVED if kicked else texts.PANEL_REMOVED_KICK_FAILED
        await _tell(bot, uid, texts.ACCESS_REMOVED)
        await _redraw(call, db, config, note=template.format(name=escape(removed.name)))
        await call.answer("✅")
        return

    await call.answer()


async def _remove_from_group(bot: Bot, config: Config, uid: int) -> bool:
    """Ban and unban: the person leaves the control group but can be invited back."""
    try:
        await bot.ban_chat_member(config.admin_group_id, uid)
    except TelegramAPIError:
        log.warning("Could not remove %s from the control group (no 'Ban users' right?)", uid)
        return False
    try:
        await bot.unban_chat_member(config.admin_group_id, uid, only_if_banned=True)
    except TelegramAPIError:
        log.warning("%s removed from the control group but is still banned there", uid)
    return True
