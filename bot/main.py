"""Entry point: python -m bot.main"""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.base import BaseStorage
from aiogram.fsm.storage.memory import MemoryStorage

from bot.config import Config, load_config
from bot.db import Database
from bot.handlers import access, admin, appeal, dialog, start, stats, status
from bot.services.delivery import deliver_pending
from bot.services.disk import DiskMonitor
from bot.services.report import report_loop
from bot.services.storage import DiskFullError, store_pending

RETRY_INTERVAL_SEC = 300
log = logging.getLogger(__name__)


def make_storage(config: Config) -> BaseStorage:
    """RedisStorage when REDIS_URL is set (forms survive restarts), else MemoryStorage."""
    if config.redis_url:
        from aiogram.fsm.storage.redis import RedisStorage

        return RedisStorage.from_url(config.redis_url)
    return MemoryStorage()


def build_dispatcher(
    config: Config, db: Database, storage: BaseStorage | None = None
) -> Dispatcher:
    # MemoryStorage loses half-filled forms on restart: set REDIS_URL in production.
    dp = Dispatcher(storage=storage or make_storage(config))
    dp["config"] = config
    dp["db"] = db
    dp["disk"] = DiskMonitor(config)
    # dialog goes before appeal: a citizen's reply to an operator must win over the
    # appeal form's catch-all handlers, even mid-form. Its fallback goes last: it takes
    # private messages that nothing else handled.
    dp.include_routers(
        # /admin, /adminlar and the owner's buttons go first: they must work even
        # while a citizen form is half-filled.
        access.router,
        admin.router,
        # Group commands (/masul, /hisobot) go before dialog: /masul is sent as a Reply.
        stats.router,
        dialog.router,
        start.router,
        appeal.router,
        status.router,
        dialog.fallback_router,
    )
    return dp


def log_access_mode(config: Config) -> None:
    """One line at start: roles on, or one WARNING for legacy mode."""
    if config.owner_id is None:
        log.warning(
            "OWNER_ID is not set: access control is off (legacy mode), everyone in the "
            "control group can work with appeals. Set OWNER_ID in .env."
        )
    else:
        log.info("Access control on, owner %s", config.owner_id)


async def retry_loop(bot: Bot, config: Config, db: Database, disk: DiskMonitor) -> None:
    while True:
        try:
            await deliver_pending(bot, config, db)
        except Exception:
            # Never let one failure (e.g. a DB error) stop retries for good.
            log.exception("Retry pass failed; will try again later")
        try:
            # Files whose download failed earlier (or rows from before this version).
            await store_pending(bot, config, db)
        except DiskFullError:
            log.error("Disk full: pending files not downloaded")
            await disk.alert_full(bot)
        except Exception:
            log.exception("Storing pending files failed; will try again later")
        await asyncio.sleep(RETRY_INTERVAL_SEC)


async def disk_loop(bot: Bot, config: Config, disk: DiskMonitor) -> None:
    while True:
        try:
            await disk.check(bot)
        except Exception:
            log.exception("Disk check failed; will try again later")
        await asyncio.sleep(config.disk_check_interval_sec)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    config = load_config()
    log_access_mode(config)
    db = Database(config.db_path)
    await db.connect()
    bot = Bot(config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(config, db)

    if config.redis_url:
        # Fail fast with a clear message instead of erroring on every update.
        await dp.storage.redis.ping()
        log.info("FSM storage: Redis")
    else:
        log.warning("FSM storage: memory (half-filled forms are lost on restart)")

    disk: DiskMonitor = dp["disk"]
    tasks = [
        asyncio.create_task(retry_loop(bot, config, db, disk)),
        asyncio.create_task(disk_loop(bot, config, disk)),
        asyncio.create_task(report_loop(bot, config, db)),
    ]
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        for task in tasks:
            task.cancel()
        await dp.storage.close()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
