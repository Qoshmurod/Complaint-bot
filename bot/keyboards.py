"""Inline / reply keyboards and callback data schemas."""
from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import texts
from bot.regions import REGIONS


class ConsentCb(CallbackData, prefix="cns"):
    agree: str  # "1" / "0"


class RegionCb(CallbackData, prefix="reg"):
    code: str


class DistrictCb(CallbackData, prefix="dst"):
    code: str
    idx: int


class TypeCb(CallbackData, prefix="typ"):
    kind: str  # "anon" / "open"


class NavCb(CallbackData, prefix="nav"):
    to: str  # "regions" / "districts"


class ConfirmCb(CallbackData, prefix="cnf"):
    action: str  # "send" / "abort"


class DialogPickCb(CallbackData, prefix="dlg"):
    appeal_id: int  # 0 = start a new appeal


class WriteCb(CallbackData, prefix="wr"):
    appeal_id: int


class StatusCb(CallbackData, prefix="st"):
    appeal_id: int
    status: str


class MasulCb(CallbackData, prefix="ms"):
    code: str  # region code, or "x" to cancel
    uid: int  # Telegram id of the person being made responsible


def consent_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✅ Roziman", callback_data=ConsentCb(agree="1"))
    b.button(text="❌ Rozi emasman", callback_data=ConsentCb(agree="0"))
    b.adjust(2)
    return b.as_markup()


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=texts.BTN_NEW)],
            [KeyboardButton(text=texts.BTN_MY), KeyboardButton(text=texts.BTN_HELP)],
        ],
        resize_keyboard=True,
    )


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=texts.BTN_CANCEL)]], resize_keyboard=True
    )


def phone_kb(required: bool) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text=texts.BTN_SHARE_PHONE, request_contact=True)]]
    if not required:
        rows.append([KeyboardButton(text=texts.BTN_SKIP)])
    rows.append([KeyboardButton(text=texts.BTN_CANCEL)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def attachments_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=texts.BTN_DONE)], [KeyboardButton(text=texts.BTN_CANCEL)]],
        resize_keyboard=True,
    )


def regions_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for code, (name, _) in REGIONS.items():
        b.button(text=name, callback_data=RegionCb(code=code))
    b.adjust(2)
    return b.as_markup()


def districts_kb(code: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for idx, name in enumerate(REGIONS[code][1]):
        b.button(text=name, callback_data=DistrictCb(code=code, idx=idx))
    b.button(text="⬅️ Orqaga", callback_data=NavCb(to="regions"))
    b.adjust(2)
    return b.as_markup()


def type_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text=texts.KIND_ANON, callback_data=TypeCb(kind="anon"))
    b.button(text=texts.KIND_OPEN, callback_data=TypeCb(kind="open"))
    b.button(text="⬅️ Orqaga", callback_data=NavCb(to="districts"))
    b.adjust(2, 1)
    return b.as_markup()


def confirm_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text=texts.BTN_SEND, callback_data=ConfirmCb(action="send"))
    b.button(text=texts.BTN_ABORT, callback_data=ConfirmCb(action="abort"))
    b.adjust(2)
    return b.as_markup()


def status_kb(appeal_id: int, current: str) -> InlineKeyboardMarkup:
    """Status buttons shown under each appeal in the control group."""
    b = InlineKeyboardBuilder()
    for key, label in texts.STATUSES.items():
        if key in ("new", current):
            continue
        b.button(text=label, callback_data=StatusCb(appeal_id=appeal_id, status=key))
    b.adjust(2)
    return b.as_markup()


def dialog_pick_kb(appeals: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    """Choose which open appeal a message is about, or start a new one.

    `appeals` holds (appeal_id, button label) pairs.
    """
    b = InlineKeyboardBuilder()
    for appeal_id, label in appeals:
        b.button(text=label, callback_data=DialogPickCb(appeal_id=appeal_id))
    b.button(text=texts.BTN_NEW_APPEAL, callback_data=DialogPickCb(appeal_id=0))
    b.adjust(1)
    return b.as_markup()


def write_about_kb(numbers: list[tuple[int, str]]) -> InlineKeyboardMarkup | None:
    """"Write about this appeal" buttons for open appeals: (appeal_id, number) pairs."""
    if not numbers:
        return None
    b = InlineKeyboardBuilder()
    for appeal_id, number in numbers:
        b.button(
            text=texts.BTN_WRITE_ABOUT.format(number=number),
            callback_data=WriteCb(appeal_id=appeal_id),
        )
    b.adjust(1)
    return b.as_markup()


def write_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=texts.BTN_WRITE_DONE)]], resize_keyboard=True
    )


def masul_regions_kb(uid: int) -> InlineKeyboardMarkup:
    """Region picker for making `uid` the responsible person (control group)."""
    b = InlineKeyboardBuilder()
    for code, (name, _) in REGIONS.items():
        b.button(text=name, callback_data=MasulCb(code=code, uid=uid))
    b.button(text=texts.BTN_CANCEL, callback_data=MasulCb(code="x", uid=uid))
    b.adjust(2)
    return b.as_markup()
