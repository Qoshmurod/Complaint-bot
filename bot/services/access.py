"""Who may do what in the control group.

Roles: owner (OWNER_ID in .env), super admin and operator (approved by the owner,
stored in the `roles` table). Telegram group administrator status gives no rights.
A report viewer ('viewer') may only get reports in a private chat with the bot; it has
no rights in the control group.
Roles are read from the database on every action, so a removed person loses access
at once, without a restart.

When OWNER_ID is empty the bot runs in legacy mode: everyone in the control group may
act, and /masul changes are allowed to Telegram group administrators, as before.
"""
from aiogram.types import Message, User

from bot import texts
from bot.config import Config
from bot.db import Database

OWNER = "owner"
SUPER = "super"
OPERATOR = "operator"
VIEWER = "viewer"
LEVEL = {VIEWER: 0, OPERATOR: 1, SUPER: 2, OWNER: 3}
# Who may get period reports in a private chat with the bot.
REPORT_ROLES = frozenset({OWNER, SUPER, VIEWER})

# Telegram's placeholder user for messages an anonymous admin sends "as the group".
ANONYMOUS_ADMIN_BOT_ID = 1087968824


def enabled(config: Config) -> bool:
    return config.owner_id is not None


def is_owner(config: Config, user_id: int | None) -> bool:
    return enabled(config) and user_id is not None and user_id == config.owner_id


async def role_of(db: Database, config: Config, user_id: int | None) -> str | None:
    if user_id is None:
        return None
    if is_owner(config, user_id):
        return OWNER
    stored = await db.get_role(user_id)
    return stored.role if stored else None


async def has_role(db: Database, config: Config, user_id: int | None, need: str) -> bool:
    role = await role_of(db, config, user_id)
    return role is not None and LEVEL[role] >= LEVEL[need]


async def can_view_reports(db: Database, config: Config, user_id: int | None) -> bool:
    """Owner, super admins and report viewers. Off in legacy mode (no OWNER_ID)."""
    if not enabled(config):
        return False
    return await role_of(db, config, user_id) in REPORT_ROLES


def is_anonymous(message: Message) -> bool:
    """A group admin posting "as the group": the real person cannot be identified."""
    if message.sender_chat is not None and message.sender_chat.id == message.chat.id:
        return True
    return message.from_user is not None and message.from_user.id == ANONYMOUS_ADMIN_BOT_ID


def is_anonymous_user(user: User | None) -> bool:
    return user is not None and user.id == ANONYMOUS_ADMIN_BOT_ID


async def group_message_denial(
    message: Message, db: Database, config: Config, need: str = OPERATOR
) -> str | None:
    """Text to answer a control-group message with, or None when the sender may act.

    In legacy mode (no OWNER_ID) every sender may act; callers that kept extra legacy
    rules (/masul for group admins) apply them themselves.
    """
    if not enabled(config):
        return None
    if is_anonymous(message):
        return texts.ACCESS_ANONYMOUS
    user_id = message.from_user.id if message.from_user else None
    if await has_role(db, config, user_id, need):
        return None
    if need == SUPER and await has_role(db, config, user_id, OPERATOR):
        return texts.ACCESS_SUPER_ONLY
    return texts.ACCESS_DENIED


async def callback_denial(
    user: User, db: Database, config: Config, need: str = OPERATOR
) -> str | None:
    """Pop-up text for a button press in the control group, or None when allowed."""
    if not enabled(config):
        return None
    if is_anonymous_user(user):
        return texts.ACCESS_ANONYMOUS
    if await has_role(db, config, user.id, need):
        return None
    if need == SUPER and await has_role(db, config, user.id, OPERATOR):
        return texts.ACCESS_SUPER_ONLY
    return texts.ACCESS_DENIED_POPUP
