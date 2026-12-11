"""Control-group actions: changing appeal status."""
import logging

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery

from bot import texts
from bot.config import Config
from bot.db import Database
from bot.keyboards import StatusCb, status_kb
from bot.services import access
from bot.services.delivery import format_group_message

log = logging.getLogger(__name__)
router = Router(name="admin")


@router.callback_query(StatusCb.filter())
async def on_status(
    call: CallbackQuery, callback_data: StatusCb, db: Database, config: Config, bot: Bot
) -> None:
    # Only buttons pressed inside the configured control group are honoured.
    if call.message is None or call.message.chat.id != config.admin_group_id:
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    # Only the role stored in the bot counts; Telegram group admin status gives none.
    denial = await access.callback_denial(call.from_user, db, config)
    if denial is not None:
        log.warning("Status change of appeal %s refused for %s", callback_data.appeal_id, call.from_user.id)
        await call.answer(denial, show_alert=True)
        return
    if callback_data.status not in texts.STATUSES:
        await call.answer()
        return

    appeal = await db.set_status(callback_data.appeal_id, callback_data.status)
    if appeal is None:
        await call.answer("Holat o'zgarmadi")
        return

    files = len(await db.get_attachments(appeal.id))
    await call.message.edit_text(
        format_group_message(appeal, files, config.timezone, changed_by=call.from_user.full_name),
        reply_markup=status_kb(appeal.id, appeal.status),
    )
    log.info("Appeal %s -> %s by admin %s", appeal.id, appeal.status, call.from_user.id)

    try:
        await bot.send_message(
            appeal.user_id,
            texts.STATUS_CHANGED.format(number=appeal.number, status=texts.STATUSES[appeal.status]),
        )
    except TelegramAPIError:
        log.warning("Could not notify user about appeal %s (bot blocked?)", appeal.id)

    await call.answer(texts.STATUSES[appeal.status])
