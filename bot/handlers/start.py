"""/start, legal consent, help and utility commands."""
from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot import texts
from bot.db import Database
from bot.keyboards import ConsentCb, consent_kb, main_menu_kb

router = Router(name="start")


@router.message(CommandStart(), F.chat.type == "private")
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.WELCOME)
    await message.answer(texts.DISCLAIMER, reply_markup=consent_kb())


@router.callback_query(ConsentCb.filter())
async def on_consent(call: CallbackQuery, callback_data: ConsentCb, db: Database) -> None:
    await call.message.edit_reply_markup(reply_markup=None)
    if callback_data.agree == "1":
        await db.set_consent(call.from_user.id)
        await call.message.answer(texts.CONSENT_ACCEPTED, reply_markup=main_menu_kb())
    else:
        # Declining must also withdraw any consent given earlier.
        await db.revoke_consent(call.from_user.id)
        await call.message.answer(texts.CONSENT_DECLINED)
    await call.answer()


@router.message(Command("help"), F.chat.type == "private")
@router.message(F.text == texts.BTN_HELP, F.chat.type == "private")
async def cmd_help(message: Message) -> None:
    await message.answer(texts.HELP)


@router.message(Command("id"), F.chat.type.in_({"group", "supergroup"}))
async def cmd_chat_id(message: Message) -> None:
    """Helper for setup: shows the group's chat id to put into ADMIN_GROUP_ID."""
    await message.reply(f"Chat ID: <code>{message.chat.id}</code>")


@router.message(Command("id"), F.chat.type == "private")
async def cmd_my_id(message: Message) -> None:
    """Helper for setup: shows the person's own Telegram id (for OWNER_ID)."""
    await message.answer(texts.MY_ID.format(id=message.from_user.id))
