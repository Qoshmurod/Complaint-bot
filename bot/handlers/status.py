"""User's own appeals list."""
from html import escape
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from bot import texts
from bot.config import Config
from bot.db import Database
from bot.keyboards import write_about_kb

router = Router(name="status")
router.message.filter(F.chat.type == "private")


@router.message(Command("status"))
@router.message(F.text == texts.BTN_MY)
async def my_appeals(message: Message, db: Database, config: Config) -> None:
    appeals = await db.list_user_appeals(message.from_user.id)
    if not appeals:
        await message.answer(texts.MY_EMPTY)
        return
    tz = ZoneInfo(config.timezone)
    rows = [
        texts.MY_ROW.format(
            number=a.number,
            date=a.created_at.astimezone(tz).strftime("%d.%m.%Y %H:%M"),
            region=escape(a.region),
            district=escape(a.district),
            status=texts.STATUSES[a.status],
        )
        for a in appeals
    ]
    # One "write about this appeal" button per open appeal; closed ones get none.
    open_ones = [(a.id, a.number) for a in appeals if not a.is_closed]
    hint = texts.MY_WRITE_HINT if open_ones else ""
    await message.answer(
        texts.MY_HEADER + "".join(rows) + hint, reply_markup=write_about_kb(open_ones)
    )
