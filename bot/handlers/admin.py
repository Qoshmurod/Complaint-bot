"""Control-group actions: changing appeal status and extending the deadline."""
import logging
from zoneinfo import ZoneInfo

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery

from bot import texts
from bot.config import Config
from bot.db import Database
from bot.db import utcnow
from bot.keyboards import ExtendCb, StatusCb, extend_confirm_kb
from bot.services import access
from bot.services.deadline import appeal_kb, can_extend, extended_deadline, usual_deadline
from bot.services.delivery import group_header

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

    await call.message.edit_text(
        await group_header(db, config, appeal, changed_by=call.from_user.full_name),
        reply_markup=appeal_kb(appeal, config),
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


def _local_date(moment, config: Config) -> str:
    return moment.astimezone(ZoneInfo(config.timezone)).strftime("%d.%m.%Y")


@router.callback_query(ExtendCb.filter())
async def on_extend(
    call: CallbackQuery, callback_data: ExtendCb, db: Database, config: Config, bot: Bot
) -> None:
    """Extend the deadline once (extra checking allowed by law): ask, then confirm."""
    if call.message is None or call.message.chat.id != config.admin_group_id:
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    denial = await access.callback_denial(call.from_user, db, config)
    if denial is not None:
        log.warning("Deadline extension of appeal %s refused for %s", callback_data.appeal_id, call.from_user.id)
        await call.answer(denial, show_alert=True)
        return
    appeal = await db.get_appeal(callback_data.appeal_id)
    if appeal is None:
        await call.answer()
        return

    if callback_data.step == "no":
        await call.message.edit_reply_markup(reply_markup=appeal_kb(appeal, config))
        await call.answer()
        return
    if not can_extend(appeal, config, utcnow()):
        await call.message.edit_reply_markup(reply_markup=appeal_kb(appeal, config))
        await call.answer(texts.EXTEND_REFUSED, show_alert=True)
        return
    due = extended_deadline(appeal, config)
    if callback_data.step == "ask":
        await call.message.edit_reply_markup(
            reply_markup=extend_confirm_kb(appeal.id, _local_date(due, config))
        )
        await call.answer()
        return

    updated = await db.extend_deadline(
        appeal.id, due, by=call.from_user.id, latest=usual_deadline(appeal, config)
    )
    if updated is None:
        await call.message.edit_reply_markup(reply_markup=appeal_kb(appeal, config))
        await call.answer(texts.EXTEND_REFUSED, show_alert=True)
        return
    log.info("Deadline of appeal %s extended to %s by %s", appeal.id, due.isoformat(), call.from_user.id)
    await call.message.edit_text(
        await group_header(db, config, updated), reply_markup=appeal_kb(updated, config)
    )
    try:
        await bot.send_message(
            updated.user_id,
            texts.EXTEND_CITIZEN.format(number=updated.number, date=_local_date(due, config)),
        )
    except TelegramAPIError:
        log.warning("Could not notify user about the extension of appeal %s", appeal.id)
    await call.answer(texts.EXTEND_DONE)
