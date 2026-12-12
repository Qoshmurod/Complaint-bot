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


class ExtendCb(CallbackData, prefix="ext"):
    appeal_id: int
    step: str  # "ask" (show confirmation) / "yes" / "no" (back to status buttons)


class ReportCb(CallbackData, prefix="rep"):
    period: str  # "w" week / "m" month / "h" half-year / "y" year
    prev: int  # 0 = current period so far, 1 = the previous whole period


class ExcelCb(CallbackData, prefix="rx"):
    period: str  # "w" / "m" / "h" / "y" as in ReportCb, or "d" for a date range
    prev: int = 0  # as in ReportCb; 0 for a date range
    a: str = ""  # date range only: first day, YYYYMMDD (local)
    b: str = ""  # date range only: last day, YYYYMMDD (local, inclusive)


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


def status_kb(appeal_id: int, current: str, can_extend: bool = False) -> InlineKeyboardMarkup:
    """Status buttons shown under each appeal in the control group.

    `can_extend` adds the "extend the deadline" button (open, not extended yet, and the
    usual deadline has not passed; see bot/services/deadline.py).
    """
    b = InlineKeyboardBuilder()
    count = 0
    for key, label in texts.STATUSES.items():
        if key in ("new", current):
            continue
        b.button(text=label, callback_data=StatusCb(appeal_id=appeal_id, status=key))
        count += 1
    sizes = [2] * (count // 2) + ([1] if count % 2 else [])
    if can_extend:
        b.button(text=texts.BTN_EXTEND, callback_data=ExtendCb(appeal_id=appeal_id, step="ask"))
        sizes.append(1)
    b.adjust(*sizes)
    return b.as_markup()


def extend_confirm_kb(appeal_id: int, date: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text=texts.BTN_EXTEND_YES.format(date=date), callback_data=ExtendCb(appeal_id=appeal_id, step="yes"))
    b.button(text=texts.BTN_EXTEND_NO, callback_data=ExtendCb(appeal_id=appeal_id, step="no"))
    b.adjust(1)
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


# --- access control -------------------------------------------------------------
# Callback data carries only the action and the target user id. The role is always
# read from the database, and every handler checks that the presser is the owner.
class AccessCb(CallbackData, prefix="acc"):
    action: str  # "op" / "super" / "view" / "rej"
    uid: int


class PanelCb(CallbackData, prefix="pnl"):
    # "chg" / "del" / "yes" / "back"; "op" / "super" / "rej" decide a waiting request
    # from the panel (same as AccessCb, but the panel is redrawn afterwards).
    action: str
    uid: int


def access_request_kb(uid: int, can_grant_super: bool = True) -> InlineKeyboardMarkup:
    """Buttons of a new request. Super admins get no ⭐: only the owner gives that role."""
    kb = InlineKeyboardBuilder()
    kb.button(text=texts.BTN_GRANT_OPERATOR, callback_data=AccessCb(action="op", uid=uid))
    if can_grant_super:
        kb.button(text=texts.BTN_GRANT_SUPER, callback_data=AccessCb(action="super", uid=uid))
    kb.button(text=texts.BTN_GRANT_VIEWER, callback_data=AccessCb(action="view", uid=uid))
    kb.button(text=texts.BTN_REJECT, callback_data=AccessCb(action="rej", uid=uid))
    if can_grant_super:
        kb.adjust(2, 2)
    else:
        kb.adjust(2, 1)
    return kb.as_markup()


def staff_panel_kb(
    staff: list[tuple[int, str]], pending: list[int], owner_view: bool = True
) -> InlineKeyboardMarkup | None:
    """Rows numbered like the panel text: change/remove per person, then requests.

    `staff` holds (user id, role). 🔁 only swaps operator and super admin, so it is shown
    to the owner only, and never for report viewers. A super admin's panel (owner_view
    False) has no 🔁 and no ⭐.
    """
    kb = InlineKeyboardBuilder()
    sizes = []
    for n, (uid, role) in enumerate(staff, 1):
        can_change = owner_view and role != "viewer"
        if can_change:
            kb.button(text=texts.BTN_CHANGE_ROLE.format(n=n), callback_data=PanelCb(action="chg", uid=uid))
        kb.button(text=texts.BTN_REMOVE.format(n=n), callback_data=PanelCb(action="del", uid=uid))
        sizes.append(2 if can_change else 1)
    for n, uid in enumerate(pending, 1):
        kb.button(text=f"👮 {n}", callback_data=PanelCb(action="op", uid=uid))
        if owner_view:
            kb.button(text=f"⭐ {n}", callback_data=PanelCb(action="super", uid=uid))
        kb.button(text=f"📊 {n}", callback_data=PanelCb(action="view", uid=uid))
        kb.button(text=f"❌ {n}", callback_data=PanelCb(action="rej", uid=uid))
        sizes.append(4 if owner_view else 3)
    if not sizes:
        return None
    kb.adjust(*sizes)
    return kb.as_markup()


def confirm_remove_kb(uid: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=texts.BTN_YES, callback_data=PanelCb(action="yes", uid=uid))
    kb.button(text=texts.BTN_NO, callback_data=PanelCb(action="back", uid=0))
    return kb.as_markup()


# --- period reports (private chat) ---------------------------------------------------
def excel_kb(data: "ExcelCb") -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=texts.BTN_EXCEL, callback_data=data)
    return kb.as_markup()


def report_menu_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for (period, prev), label in texts.REPORT_PERIOD_BUTTONS.items():
        kb.button(text=label, callback_data=ReportCb(period=period, prev=prev))
    kb.adjust(2)
    return kb.as_markup()
