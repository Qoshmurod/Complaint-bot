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
    # Telegram id of the bot owner. None = legacy mode: no roles, everyone in the
    # control group may act (as before access control existed).
    owner_id: int | None = None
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
    # Deadline to resolve an appeal, counted from the moment it was received.
    deadline_days: int = 15
    # When the law allows extra checking, an operator may extend the deadline once,
    # to this many days after receipt ("one month").
    extended_deadline_days: int = 30
    # Closed (or still open) up to this many days past the deadline: yellow; more: red.
    deadline_grace_days: int = 3
    # The rating in the weekly report covers appeals received in the last N days.
    rating_days: int = 90
    # Weekly report to the control group: weekday (0 = Monday) and local time HH:MM.
    weekly_report_weekday: int = 0
    weekly_report_time: str = "09:00"


def _thresholds(raw: str) -> tuple[int, ...]:
    values = sorted({int(p) for p in raw.replace(" ", "").split(",") if p})
    if not values or any(not 0 < v < 100 for v in values):
        raise RuntimeError("DISK_ALERT_THRESHOLDS must be percentages 1-99, e.g. 80,90")
    return tuple(values)


def _hhmm(raw: str) -> str:
    try:
        hh, mm = (int(x) for x in raw.strip().split(":"))
    except ValueError:
        raise RuntimeError("WEEKLY_REPORT_TIME must be HH:MM, e.g. 09:00") from None
    if not (0 <= hh < 24 and 0 <= mm < 60):
        raise RuntimeError("WEEKLY_REPORT_TIME must be HH:MM, e.g. 09:00")
    return f"{hh:02d}:{mm:02d}"


def _positive(name: str, default: str, minimum: int = 1) -> int:
    value = int(os.getenv(name, default))
    if value < minimum:
        raise RuntimeError(f"{name} must be at least {minimum}")
    return value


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
        owner_id=_owner_id(os.getenv("OWNER_ID", "")),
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
        deadline_days=_positive("DEADLINE_DAYS", "15"),
        extended_deadline_days=_positive("EXTENDED_DEADLINE_DAYS", "30"),
        deadline_grace_days=_positive("DEADLINE_GRACE_DAYS", "3", minimum=0),
        rating_days=_positive("RATING_DAYS", "90"),
        weekly_report_weekday=_weekday(os.getenv("WEEKLY_REPORT_WEEKDAY", "0")),
        weekly_report_time=_hhmm(os.getenv("WEEKLY_REPORT_TIME", "09:00")),
    )


def _weekday(raw: str) -> int:
    value = int(raw)
    if not 0 <= value <= 6:
        raise RuntimeError("WEEKLY_REPORT_WEEKDAY must be 0 (Monday) to 6 (Sunday)")
    return value


def _owner_id(raw: str) -> int | None:
    raw = raw.strip()
    if not raw:
        return None
    if not raw.isdigit() or int(raw) <= 0:
        raise RuntimeError(
            "OWNER_ID must be your numeric Telegram user id, e.g. 123456789 "
            "(send /id to the bot in a private chat)"
        )
    return int(raw)
