"""User's own appeals list."""
from html import escape
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from bot import texts
from bot.config import Config
from bot.db import Database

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
    await message.answer(texts.MY_HEADER + "".join(rows))
