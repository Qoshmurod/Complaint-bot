"""Entry point: python -m bot.main"""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from bot.config import Config, load_config
from bot.db import Database
from bot.handlers import admin, appeal, dialog, start, status
from bot.services.delivery import deliver_pending

RETRY_INTERVAL_SEC = 300
log = logging.getLogger(__name__)


def build_dispatcher(config: Config, db: Database) -> Dispatcher:
    # MemoryStorage loses in-progress forms on restart; use RedisStorage in production.
    dp = Dispatcher(storage=MemoryStorage())
    dp["config"] = config
    dp["db"] = db
    # dialog goes before appeal: a citizen's reply to an operator must win over the
    # appeal form's catch-all handlers, even mid-form. Its fallback goes last: it takes
    # private messages that nothing else handled.
    dp.include_routers(
        admin.router,
        dialog.router,
        start.router,
        appeal.router,
        status.router,
        dialog.fallback_router,
    )
    return dp


async def retry_loop(bot: Bot, config: Config, db: Database) -> None:
    while True:
        try:
            await deliver_pending(bot, config, db)
        except Exception:
            # Never let one failure (e.g. a DB error) stop retries for good.
            log.exception("Retry pass failed; will try again later")
        await asyncio.sleep(RETRY_INTERVAL_SEC)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    config = load_config()
    db = Database(config.db_path)
    await db.connect()
    bot = Bot(config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(config, db)

    retry_task = asyncio.create_task(retry_loop(bot, config, db))
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        retry_task.cancel()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
