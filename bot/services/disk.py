"""Disk usage alerts to the control group.

The data disk is checked every DISK_CHECK_INTERVAL_SEC. An alert is posted once when
usage crosses each threshold (default 80% and 90%), not on every check. Usage must
drop a little below a threshold (HYSTERESIS_PCT) before that threshold can alert again,
so a disk hovering at 80.0% does not send an alert every few minutes.
"""
import logging
import shutil
import time
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from bot import texts
from bot.config import Config
from bot.services.storage import existing_parent

log = logging.getLogger(__name__)

HYSTERESIS_PCT = 2.0
# "Disk full, a file was not saved" alerts are sent at most this often.
FULL_ALERT_EVERY_SEC = 600


@dataclass(frozen=True)
class DiskUsage:
    total: int
    used: int
    free: int

    @property
    def percent(self) -> float:
        return 100.0 * self.used / self.total if self.total else 0.0


def _gb(n: int) -> str:
    return f"{n / 1024**3:.1f}"


class DiskMonitor:
    def __init__(self, config: Config):
        self.config = config
        self.thresholds = tuple(sorted(config.disk_alert_thresholds))
        self.level = 0  # highest threshold already alerted and still exceeded
        self._last_full_alert = float("-inf")

    def usage(self) -> DiskUsage:
        u = shutil.disk_usage(existing_parent(self.config.files_dir))
        return DiskUsage(total=u.total, used=u.used, free=u.free)

    def _new_level(self, pct: float) -> int:
        crossed = max((t for t in self.thresholds if pct >= t), default=0)
        if crossed >= self.level:
            return crossed
        # Going down: keep the current level until usage is clearly below it.
        keep = max((t for t in self.thresholds if pct >= t - HYSTERESIS_PCT), default=0)
        return min(self.level, keep)

    async def check(self, bot: Bot, usage: DiskUsage | None = None) -> int | None:
        """Post an alert if a new threshold was crossed. Returns that threshold."""
        usage = usage or self.usage()
        level = self._new_level(usage.percent)
        if level <= self.level:
            if level < self.level:
                log.info("Disk usage back to %.1f%%", usage.percent)
            self.level = level
            return None
        try:
            await bot.send_message(
                self.config.admin_group_id,
                texts.DISK_ALERT.format(
                    percent=f"{usage.percent:.0f}",
                    threshold=level,
                    free=_gb(usage.free),
                    total=_gb(usage.total),
                ),
            )
        except TelegramAPIError:
            # Level not raised: the next check tries again.
            log.exception("Could not send the disk usage alert")
            return None
        log.warning("Disk usage %.1f%% crossed %s%%", usage.percent, level)
        self.level = level
        return level

    async def alert_full(self, bot: Bot) -> bool:
        """Tell the admins a file could not be saved. Rate-limited."""
        now = time.monotonic()
        if now - self._last_full_alert < FULL_ALERT_EVERY_SEC:
            return False
        self._last_full_alert = now
        try:
            free_mb = self.usage().free // 1024**2
        except OSError:
            free_mb = 0
        try:
            await bot.send_message(
                self.config.admin_group_id, texts.DISK_FULL_ADMIN.format(free=free_mb)
            )
        except TelegramAPIError:
            log.exception("Could not send the disk full alert")
            return False
        return True
