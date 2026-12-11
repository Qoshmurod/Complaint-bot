"""Application configuration loaded from environment variables (.env)."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_group_id: int
    db_path: str = "data/appeals.db"
    phone_required: bool = False
    max_attachments: int = 10
    daily_limit: int = 5
    # Max messages a citizen may send to operators per appeal per 24 hours.
    dialog_daily_limit: int = 20
    timezone: str = "Asia/Tashkent"


def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    group = os.getenv("ADMIN_GROUP_ID", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN is not set (see .env.example)")
    if not group.lstrip("-").isdigit():
        raise RuntimeError("ADMIN_GROUP_ID must be a numeric chat id, e.g. -1001234567890")
    return Config(
        bot_token=token,
        admin_group_id=int(group),
        db_path=os.getenv("DB_PATH", "data/appeals.db"),
        phone_required=_bool("PHONE_REQUIRED", False),
        max_attachments=int(os.getenv("MAX_ATTACHMENTS", "10")),
        daily_limit=int(os.getenv("DAILY_LIMIT", "5")),
        dialog_daily_limit=int(os.getenv("DIALOG_DAILY_LIMIT", "20")),
        timezone=os.getenv("TIMEZONE", "Asia/Tashkent"),
    )
