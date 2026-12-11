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
    # Downloaded attachments (up to 20 MB) are kept here with their SHA-256.
    files_dir: str = "data/files"
    # Admins are alerted when disk usage crosses each of these percentages.
    disk_alert_thresholds: tuple[int, ...] = (80, 90)
    disk_check_interval_sec: int = 300
    # Free space kept in reserve: a download that would go below it is refused
    # as "disk full", so the database and logs never run out of room.
    disk_min_free_mb: int = 500
    # When set, FSM state (half-filled forms) lives in Redis and survives restarts.
    redis_url: str | None = None


def _thresholds(raw: str) -> tuple[int, ...]:
    values = sorted({int(p) for p in raw.replace(" ", "").split(",") if p})
    if not values or any(not 0 < v < 100 for v in values):
        raise RuntimeError("DISK_ALERT_THRESHOLDS must be percentages 1-99, e.g. 80,90")
    return tuple(values)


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
        files_dir=os.getenv("FILES_DIR", "data/files"),
        disk_alert_thresholds=_thresholds(os.getenv("DISK_ALERT_THRESHOLDS", "80,90")),
        disk_check_interval_sec=int(os.getenv("DISK_CHECK_INTERVAL_SEC", "300")),
        disk_min_free_mb=int(os.getenv("DISK_MIN_FREE_MB", "500")),
        redis_url=os.getenv("REDIS_URL", "").strip() or None,
    )
