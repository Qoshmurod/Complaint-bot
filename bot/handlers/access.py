"""Access requests and the staff panel (private chat with the bot).

- /admin: a staff member asks for access. The owner and every super admin get a message
  with 👮 Operator / ⭐ Super admin / 📊 Report viewer / ❌ Reject buttons (super admins
  get no ⭐). The first decision wins; later presses answer "already decided".
- /adminlar (or /admin sent by the owner or a super admin): the staff list with
  change-role and remove buttons, and waiting requests at the end. The owner sees
  everyone; a super admin sees and manages operators and report viewers only.

Who may give or take away which role is in access.MANAGES: the owner manages every
role, a super admin only operator and report viewer. Only the owner swaps operator and
super admin (🔁). Every button reads the presser's role and the target's current role
from the database again, so the callback data (action and target id) grants nothing.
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
    manager = await access.manager_role(db, config, user.id)
    if manager is not None:
        await state.clear()
        await _send_panel(message, db, config, manager)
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
    if await _notify_managers(bot, db, config, request):
        await message.answer(texts.ACCESS_SENT)
    else:
        await message.answer(texts.ACCESS_OWNER_UNREACHABLE)


async def _notify_managers(
    bot: Bot, db: Database, config: Config, request: AccessRequest
) -> bool:
    """Send the request to the owner and every super admin. True if anyone got it."""
    template = texts.OWNER_REQUEST if request.username else texts.OWNER_REQUEST_NO_USERNAME
    text = template.format(
        name=escape(request.name), username=escape(request.username or ""), id=request.user_id
    )
    text += "\n" + texts.OWNER_REQUEST_TIME.format(time=_local(request.requested_at, config))
    targets = [(config.owner_id, True)]
    targets += [(uid, False) for uid in await access.super_admin_ids(db) if uid != config.owner_id]
    delivered = False
    for chat_id, is_owner in targets:
        try:
            await bot.send_message(
                chat_id, text,
                reply_markup=access_request_kb(request.user_id, can_grant_super=is_owner),
            )
            delivered = True
        except TelegramAPIError:
            # The request stays saved; it is also shown in /adminlar.
            log.warning("Could not send access request of %s to %s", request.user_id, chat_id)
    return delivered


# --- owner: deciding a request -------------------------------------------------------
async def _decide(
    bot: Bot, db: Database, config: Config, actor: User, actor_role: str, uid: int, action: str
) -> str | None:
    """Grant or reject a waiting request. Returns the result line, None if already decided.

    The caller has checked that `actor_role` may give the role of `action`.
    """
    when = _local(utcnow(), config)
    by = escape(_name(actor))
    if action == "rej":
        request = await db.reject_request(uid, actor.id)
        if request is None:
            return None
        log.info("Access request of %s rejected by %s %s", uid, actor_role, actor.id)
        notice = texts.ACCESS_REJECTED
        result = texts.OWNER_DECIDED_REJECT.format(by=by, time=when)
    else:
        role = GRANT_ACTIONS[action]
        request = await db.grant_request(uid, role, actor.id)
        if request is None:
            return None
        log.info("Role %s granted to %s by %s %s", role, uid, actor_role, actor.id)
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


async def _manager(call: CallbackQuery, db: Database, config: Config) -> str | None:
    """The presser's role when they may manage roles (owner / super admin), else None."""
    role = await access.manager_role(db, config, call.from_user.id)
    if role is not None:
        return role
    log.warning("Staff panel button pressed by %s, who may not manage roles", call.from_user.id)
    await call.answer(texts.ACCESS_DENIED_POPUP, show_alert=True)
    return None


async def _may_grant(call: CallbackQuery, actor: str, action: str) -> bool:
    if action == "rej" or access.can_manage(actor, GRANT_ACTIONS[action]):
        return True
    log.warning("%s %s tried to grant %s", actor, call.from_user.id, GRANT_ACTIONS[action])
    await call.answer(texts.ACCESS_OWNER_ONLY_ROLE, show_alert=True)
    return False


@router.callback_query(AccessCb.filter())
async def on_access_decision(
    call: CallbackQuery, callback_data: AccessCb, db: Database, config: Config, bot: Bot
) -> None:
    actor = await _manager(call, db, config)
    if actor is None:
        return
    action, uid = callback_data.action, callback_data.uid
    if action not in {"rej", *GRANT_ACTIONS} or uid in (config.owner_id, call.from_user.id):
        await call.answer()
        return
    if not await _may_grant(call, actor, action):
        return
    result = await _decide(bot, db, config, call.from_user, actor, uid, action)
    if result is None:
        await call.answer(texts.ACCESS_ALREADY_DECIDED)
        return
    if call.message is not None:
        original = call.message.html_text if call.message.text else ""
        await call.message.edit_text(f"{original}\n\n{result}".strip(), reply_markup=None)
    await call.answer("✅")


# --- owner and super admins: panel -------------------------------------------------------
def _granter(uid: int | None, config: Config, names: dict[int, str]) -> str:
    if uid is not None and uid == config.owner_id:
        return texts.PANEL_BY_OWNER
    if uid is None:
        return "—"
    return escape(names.get(uid, f"ID {uid}"))


async def _panel(db: Database, config: Config, actor: str):
    """Panel text and buttons for the owner (everyone) or a super admin (op / viewer)."""
    everyone = await db.list_roles()
    names = {s.user_id: s.name for s in everyone}
    staff = [s for s in everyone if access.can_manage(actor, s.role)]
    pending = await db.pending_requests()
    owner_view = actor == access.OWNER
    lines = [texts.PANEL_TITLE]
    if staff:
        for n, s in enumerate(staff, 1):
            lines.append(
                texts.PANEL_LINE.format(
                    n=n, name=escape(s.name), role=texts.ROLE_NAMES[s.role],
                    date=_local(s.granted_at, config), id=s.user_id,
                    by=_granter(s.granted_by, config, names),
                )
            )
        lines += ["", texts.PANEL_HELP if owner_view else texts.PANEL_HELP_SUPER]
    else:
        lines.append(texts.PANEL_EMPTY if owner_view else texts.PANEL_EMPTY_SUPER)
    if pending:
        lines += ["", texts.PANEL_PENDING_TITLE]
        for n, r in enumerate(pending, 1):
            lines.append(
                texts.PANEL_PENDING_LINE.format(
                    n=n, who=_who(r.name, r.username), id=r.user_id,
                    time=_local(r.requested_at, config),
                )
            )
    kb = staff_panel_kb(
        [(s.user_id, s.role) for s in staff], [r.user_id for r in pending], owner_view
    )
    return "\n".join(lines), kb


async def _send_panel(message: Message, db: Database, config: Config, actor: str) -> None:
    text, kb = await _panel(db, config, actor)
    await message.answer(text, reply_markup=kb)


async def _redraw(
    call: CallbackQuery, db: Database, config: Config, actor: str, note: str = ""
) -> None:
    text, kb = await _panel(db, config, actor)
    if note:
        text = f"{note}\n\n{text}"
    if call.message is not None:
        await call.message.edit_text(text, reply_markup=kb)


@router.message(Command("adminlar"), F.chat.type == "private")
async def cmd_staff(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    if not access.enabled(config):
        await message.answer(texts.ACCESS_OFF)
        return
    actor = await access.manager_role(
        db, config, message.from_user.id if message.from_user else None
    )
    if actor is None:
        await message.answer(texts.ACCESS_DENIED)
        return
    await state.clear()
    await _send_panel(message, db, config, actor)


@router.callback_query(PanelCb.filter())
async def on_panel(
    call: CallbackQuery, callback_data: PanelCb, db: Database, config: Config, bot: Bot
) -> None:
    actor = await _manager(call, db, config)
    if actor is None:
        return
    action, uid = callback_data.action, callback_data.uid
    if action == "back":
        await _redraw(call, db, config, actor)
        await call.answer()
        return
    if uid in (config.owner_id, call.from_user.id):
        await call.answer(texts.ACCESS_OWNER_SELF, show_alert=True)
        return

    if action in {"rej", *GRANT_ACTIONS}:
        if not await _may_grant(call, actor, action):
            return
        result = await _decide(bot, db, config, call.from_user, actor, uid, action)
        if result is None:
            await call.answer(texts.ACCESS_ALREADY_DECIDED)
            await _redraw(call, db, config, actor)
            return
        await _redraw(call, db, config, actor, note=result)
        await call.answer("✅")
        return

    if action == "chg":
        # Operator <-> super admin: both roles must be the presser's to give (owner only).
        if not (access.can_manage(actor, access.OPERATOR) and access.can_manage(actor, access.SUPER)):
            log.warning("%s %s tried to change the role of %s", actor, call.from_user.id, uid)
            await call.answer(texts.ACCESS_OWNER_ONLY_ROLE, show_alert=True)
            return
        updated = await db.change_role(uid, call.from_user.id)
        if updated is None:
            await call.answer(texts.PANEL_NOT_FOUND, show_alert=True)
            await _redraw(call, db, config, actor)
            return
        role = texts.ROLE_NAMES[updated.role]
        log.info("Role of %s changed to %s by %s %s", uid, updated.role, actor, call.from_user.id)
        await _tell(bot, uid, texts.ACCESS_CHANGED.format(role=role))
        await _redraw(
            call, db, config, actor,
            note=texts.PANEL_CHANGED.format(name=escape(updated.name), role=role),
        )
        await call.answer("✅")
        return

    if action == "del":
        current = await db.get_role(uid)
        if current is None:
            await call.answer(texts.PANEL_NOT_FOUND, show_alert=True)
            await _redraw(call, db, config, actor)
            return
        if not access.can_manage(actor, current.role):
            log.warning("%s %s tried to remove %s (%s)", actor, call.from_user.id, uid, current.role)
            await call.answer(texts.ACCESS_OWNER_ONLY_ROLE, show_alert=True)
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
        # Only roles the presser manages are removed; the check is made under the
        # database write lock, so a role raised in the meantime stays.
        removed = await db.remove_role(uid, call.from_user.id, only=access.MANAGES[actor])
        if removed is None:
            await call.answer(texts.PANEL_NOT_FOUND, show_alert=True)
            await _redraw(call, db, config, actor)
            return
        log.info("Role %s of %s removed by %s %s", removed.role, uid, actor, call.from_user.id)
        if removed.role == access.VIEWER:
            # Report viewers are not members of the control group.
            template = texts.PANEL_REMOVED_VIEWER
        else:
            kicked = await _remove_from_group(bot, config, uid)
            template = texts.PANEL_REMOVED if kicked else texts.PANEL_REMOVED_KICK_FAILED
        await _tell(bot, uid, texts.ACCESS_REMOVED)
        await _redraw(call, db, config, actor, note=template.format(name=escape(removed.name)))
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
