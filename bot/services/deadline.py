"""Appeal deadlines and their extension.

An appeal is due DEADLINE_DAYS (15) after it was received. When the law allows extra
checking, an operator may extend it once to EXTENDED_DEADLINE_DAYS (30, "one month")
after receipt. The extension must be made before the usual deadline passes, so a
missed deadline cannot be hidden afterwards.
"""
from datetime import datetime, timedelta

from aiogram.types import InlineKeyboardMarkup

from bot.config import Config
from bot.db import Appeal, utcnow
from bot.keyboards import status_kb


def usual_deadline(appeal: Appeal, config: Config) -> datetime:
    return appeal.created_at + timedelta(days=config.deadline_days)


def extended_deadline(appeal: Appeal, config: Config) -> datetime:
    return appeal.created_at + timedelta(days=config.extended_deadline_days)


def can_extend(appeal: Appeal, config: Config, now: datetime) -> bool:
    """Open, not extended yet, and the usual deadline has not passed."""
    return (
        not appeal.is_closed
        and not appeal.is_extended
        and config.extended_deadline_days > config.deadline_days
        and now <= usual_deadline(appeal, config)
    )


def appeal_kb(appeal: Appeal, config: Config, now: datetime | None = None) -> InlineKeyboardMarkup:
    """Status buttons under an appeal, with the extend button while it is allowed."""
    return status_kb(appeal.id, appeal.status, can_extend(appeal, config, now or utcnow()))
