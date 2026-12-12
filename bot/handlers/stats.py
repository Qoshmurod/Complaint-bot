"""Responsible persons per region (/masul) and reports (/hisobot).

- Control group: /masul, /masul_ochir, /hisobot (last 7 days or a date range).
- Private chat: /hisobot for the owner, super admins and report viewers: buttons for
  the current / previous week, month, half-year and year, or a date range. These
  reports show the republic total, every region (zeros too) and its districts.
  Every private report has a button that sends the same report as an Excel file.
"""
import asyncio
import logging
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, CallbackQuery, Message, User

from bot import texts
from bot.config import Config
from bot.db import Database, utcnow
from bot.keyboards import ExcelCb, MasulCb, ReportCb, excel_kb, masul_regions_kb, report_menu_kb
from bot.regions import REGIONS, find_region
from bot.services import access
from bot.services.excel import build_workbook, file_name, period_code
from bot.services.report import (
    Report,
    build_report,
    local_midnight,
    period_report,
    render_report,
    send_report,
)

log = logging.getLogger(__name__)
router = Router(name="stats")

ADMIN_STATUSES = {ChatMemberStatus.CREATOR, ChatMemberStatus.ADMINISTRATOR}
MAX_REPORT_DAYS = 366
CODES = ", ".join(f"<code>{c}</code>" for c in REGIONS)


def in_control_group(message: Message, config: Config) -> bool:
    return message.chat.id == config.admin_group_id


def person_name(user: User) -> str:
    name = user.full_name or f"ID {user.id}"
    return f"{name} (@{user.username})" if user.username else name


async def is_group_admin(bot: Bot, config: Config, message: Message, user: User | None) -> bool:
    # Anonymous group admins post as the group itself.
    if message.sender_chat is not None and message.sender_chat.id == config.admin_group_id:
        return True
    if user is None:
        return False
    try:
        member = await bot.get_chat_member(config.admin_group_id, user.id)
    except TelegramAPIError:
        log.warning("Could not check admin rights of %s", user.id)
        return False
    return member.status in ADMIN_STATUSES


async def change_denial(bot: Bot, config: Config, db: Database, message: Message) -> str | None:
    """Who may change responsible persons: super admin and owner (legacy: group admins)."""
    if access.enabled(config):
        return await access.group_message_denial(message, db, config, need=access.SUPER)
    if await is_group_admin(bot, config, message, message.from_user):
        return None
    return texts.MASUL_ADMINS_ONLY


async def masul_list(db: Database) -> str:
    current = await db.list_responsibles()
    lines = []
    for code, (region, _) in REGIONS.items():
        resp = current.get(code)
        lines.append(
            texts.MASUL_LIST_LINE.format(
                region=escape(region), code=code,
                name=escape(resp.name) if resp else texts.MASUL_NONE,
            )
        )
    return texts.MASUL_HELP.format(list="\n".join(lines), codes=CODES)


async def _assign(db: Database, code: str, user_id: int, name: str, by: int | None) -> str:
    assigned, moved = await db.set_responsible(code, user_id, name, by)
    log.info("Responsible for %s set to %s by %s", code, user_id, by)
    return texts.MASUL_SET.format(
        region=escape(REGIONS[code][0]), name=escape(name), assigned=assigned, moved=moved
    )


async def _name_by_id(bot: Bot, config: Config, user_id: int, db: Database) -> str:
    try:
        member = await bot.get_chat_member(config.admin_group_id, user_id)
        return person_name(member.user)
    except (TelegramAPIError, AttributeError):
        known = (await db.staff_names()).get(user_id)
        return known or f"ID {user_id}"


@router.message(Command("masul"), F.chat.type.in_({"group", "supergroup"}))
async def on_masul(
    message: Message, command: CommandObject, db: Database, config: Config, bot: Bot
) -> None:
    if not in_control_group(message, config):
        return
    args = (command.args or "").split()
    target = message.reply_to_message.from_user if message.reply_to_message else None
    if target is None and not args:
        denial = await access.group_message_denial(message, db, config)
        if denial is not None:
            await message.reply(denial)
            return
        await message.reply(await masul_list(db))
        return
    denial = await change_denial(bot, config, db, message)
    if denial is not None:
        await message.reply(denial)
        return
    by = message.from_user.id if message.from_user else None

    if not args:
        # Reply without a region: let the admin pick it.
        if target.is_bot:
            await message.reply(texts.MASUL_NO_BOTS)
            return
        await db.save_staff_name(target.id, person_name(target))
        await message.reply(
            texts.MASUL_PICK_REGION.format(name=escape(person_name(target))),
            reply_markup=masul_regions_kb(target.id),
        )
        return

    # The region may be several words ("Qashqadaryo viloyati"); a trailing number is an id.
    user_id = int(args[-1]) if len(args) > 1 and args[-1].isdigit() else None
    query = " ".join(args[:-1] if user_id is not None else args)
    code = find_region(query)
    if code is None:
        await message.reply(texts.MASUL_BAD_REGION.format(query=escape(query), codes=CODES))
        return
    if user_id is not None:
        name = await _name_by_id(bot, config, user_id, db)
    elif target is not None:
        if target.is_bot:
            await message.reply(texts.MASUL_NO_BOTS)
            return
        user_id, name = target.id, person_name(target)
    else:
        await message.reply(texts.MASUL_NEED_TARGET.format(code=code))
        return
    await message.reply(await _assign(db, code, user_id, name, by))


@router.callback_query(MasulCb.filter())
async def on_masul_pick(
    call: CallbackQuery, callback_data: MasulCb, db: Database, config: Config, bot: Bot
) -> None:
    if call.message is None or call.message.chat.id != config.admin_group_id:
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    if access.enabled(config):
        denial = await access.callback_denial(call.from_user, db, config, need=access.SUPER)
        if denial is not None:
            await call.answer(denial, show_alert=True)
            return
    else:
        try:
            member = await bot.get_chat_member(config.admin_group_id, call.from_user.id)
            allowed = member.status in ADMIN_STATUSES
        except TelegramAPIError:
            allowed = False
        if not allowed:
            await call.answer(texts.MASUL_ADMINS_ONLY, show_alert=True)
            return
    if callback_data.code == "x":
        await call.message.edit_text(texts.MASUL_CANCELLED)
        await call.answer()
        return
    if callback_data.code not in REGIONS:
        await call.answer()
        return
    name = (await db.staff_names()).get(callback_data.uid) or f"ID {callback_data.uid}"
    text = await _assign(db, callback_data.code, callback_data.uid, name, call.from_user.id)
    await call.message.edit_text(text)
    await call.answer("✅")


@router.message(Command("masul_ochir"), F.chat.type.in_({"group", "supergroup"}))
async def on_masul_remove(
    message: Message, command: CommandObject, db: Database, config: Config, bot: Bot
) -> None:
    if not in_control_group(message, config):
        return
    denial = await change_denial(bot, config, db, message)
    if denial is not None:
        await message.reply(denial)
        return
    query = (command.args or "").strip()
    code = find_region(query)
    if code is None:
        await message.reply(texts.MASUL_BAD_REGION.format(query=escape(query), codes=CODES))
        return
    region = escape(REGIONS[code][0])
    if await db.remove_responsible(code):
        log.info("Responsible for %s removed by %s", code, message.from_user.id if message.from_user else None)
        await message.reply(texts.MASUL_REMOVED.format(region=region))
    else:
        await message.reply(texts.MASUL_NOT_SET.format(region=region))


def parse_range(args: str, tz: ZoneInfo) -> tuple[datetime, datetime] | None:
    """'DD.MM.YYYY DD.MM.YYYY' -> [first day 00:00, day after last 00:00) in UTC."""
    parts = args.split()
    if len(parts) != 2:
        return None
    try:
        first, last = (datetime.strptime(p, "%d.%m.%Y").date() for p in parts)
    except ValueError:
        return None
    if last < first:
        return None
    return local_midnight(first, tz), local_midnight(last + timedelta(days=1), tz)


@router.message(Command("hisobot"), F.chat.type.in_({"group", "supergroup"}))
async def on_report(
    message: Message, command: CommandObject, db: Database, config: Config, bot: Bot
) -> None:
    if not in_control_group(message, config):
        return
    denial = await access.group_message_denial(message, db, config)
    if denial is not None:
        await message.reply(denial)
        return
    tz = ZoneInfo(config.timezone)
    now = utcnow()
    if command.args:
        period = parse_range(command.args, tz)
        if period is None:
            await message.reply(texts.REPORT_BAD_ARGS)
            return
        start, end = period
        if end - start > timedelta(days=MAX_REPORT_DAYS):
            await message.reply(texts.REPORT_RANGE_TOO_LONG.format(max=MAX_REPORT_DAYS))
            return
        rating_start, rating_end = start, end
    else:
        # Last 7 days up to now (end is exclusive: +1 s takes in this very second);
        # the rating covers the usual RATING_DAYS window.
        end = now + timedelta(seconds=1)
        start = end - timedelta(days=7)
        rating_start, rating_end = end - timedelta(days=config.rating_days), end
    report = await build_report(
        db, config, title=texts.REPORT_ON_DEMAND, start=start, end=end,
        rating_start=rating_start, rating_end=rating_end, now=now,
    )
    await send_report(bot, message.chat.id, render_report(report), reply_to=message.message_id)


# --- private chat: period reports -----------------------------------------------------------
# Owner, super admins and report viewers get the whole republic; a regional responsible
# person (/masul) gets only their own region(s). Rights are read again on every command
# and button press, so a removed person loses access at once.
async def _report_access(
    db: Database, config: Config, user: User | None
) -> tuple[str | None, tuple[str, ...] | None]:
    """(denial text, None) when refused; (None, None) for the whole republic;
    (None, region names) for a responsible person limited to their region(s)."""
    if not access.enabled(config):
        return texts.ACCESS_OFF, None
    uid = user.id if user else None
    if await access.can_view_reports(db, config, uid):
        return None, None
    regions = await access.responsible_regions(db, uid)
    if regions:
        return None, regions
    return texts.REPORT_PRIVATE_DENIED, None


@router.message(Command("hisobot"), F.chat.type == "private")
async def on_private_report(
    message: Message, command: CommandObject, db: Database, config: Config, bot: Bot
) -> None:
    denial, regions = await _report_access(db, config, message.from_user)
    if denial is not None:
        await message.answer(denial)
        return
    if not command.args:
        menu = texts.REPORT_MENU
        if regions:
            menu += "\n\n" + texts.REPORT_SCOPE_NOTE.format(regions=escape(", ".join(regions)))
        await message.answer(menu, reply_markup=report_menu_kb())
        return
    period = parse_range(command.args, ZoneInfo(config.timezone))
    if period is None:
        await message.answer(texts.REPORT_BAD_ARGS)
        return
    start, end = period
    if end - start > timedelta(days=MAX_REPORT_DAYS):
        await message.answer(texts.REPORT_RANGE_TOO_LONG.format(max=MAX_REPORT_DAYS))
        return
    report = await build_report(
        db, config, title=texts.REPORT_ON_DEMAND, start=start, end=end,
        rating_start=start, rating_end=end, now=utcnow(), full=True, regions=regions,
    )
    a, b = period_code(start, end, ZoneInfo(config.timezone))
    await send_report(
        bot, message.chat.id, render_report(report),
        reply_markup=excel_kb(ExcelCb(period="d", a=a, b=b)),
    )


@router.callback_query(ReportCb.filter())
async def on_report_period(
    call: CallbackQuery, callback_data: ReportCb, db: Database, config: Config, bot: Bot
) -> None:
    if call.message is None or call.message.chat.type != "private":
        await call.answer()
        return
    # Rights are checked again on every press: a removed person loses access at once.
    denial, regions = await _report_access(db, config, call.from_user)
    if denial is not None:
        await call.answer(denial, show_alert=True)
        return
    if callback_data.period not in texts.REPORT_PERIOD_TITLES or callback_data.prev not in (0, 1):
        await call.answer()
        return
    await call.answer(texts.REPORT_MAKING)
    report = await period_report(
        db, config, callback_data.period, bool(callback_data.prev), regions=regions
    )
    log.info(
        "Period report %s/%s made for %s%s", callback_data.period, callback_data.prev,
        call.from_user.id, f" (regions: {', '.join(regions)})" if regions else "",
    )
    await send_report(
        bot, call.message.chat.id, render_report(report),
        reply_markup=excel_kb(ExcelCb(period=callback_data.period, prev=callback_data.prev)),
    )


def _range_from_codes(a: str, b: str, config: Config) -> tuple[datetime, datetime] | None:
    try:
        first, last = (datetime.strptime(x, "%Y%m%d").date() for x in (a, b))
    except ValueError:
        return None
    if last < first or (last - first).days + 1 > MAX_REPORT_DAYS:
        return None
    tz = ZoneInfo(config.timezone)
    return local_midnight(first, tz), local_midnight(last + timedelta(days=1), tz)


async def _excel_report(
    db: Database, config: Config, data: ExcelCb, regions: tuple[str, ...] | None = None
) -> Report | None:
    """The report the Excel button stands for: made again now, so it is up to date.

    `regions` comes from the presser's rights at the moment of the press, never from
    the button."""
    if data.period in texts.REPORT_PERIOD_TITLES and data.prev in (0, 1):
        return await period_report(db, config, data.period, bool(data.prev), regions=regions)
    if data.period == "d":
        bounds = _range_from_codes(data.a, data.b, config)
        if bounds is None:
            return None
        start, end = bounds
        return await build_report(
            db, config, title=texts.REPORT_ON_DEMAND, start=start, end=end,
            rating_start=start, rating_end=end, now=utcnow(), full=True, regions=regions,
        )
    return None


@router.callback_query(ExcelCb.filter())
async def on_report_excel(
    call: CallbackQuery, callback_data: ExcelCb, db: Database, config: Config, bot: Bot
) -> None:
    if call.message is None or call.message.chat.type != "private":
        await call.answer()
        return
    # Rights are checked again on every press, as for the text report.
    denial, regions = await _report_access(db, config, call.from_user)
    if denial is not None:
        await call.answer(denial, show_alert=True)
        return
    report = await _excel_report(db, config, callback_data, regions)
    if report is None:
        await call.answer()
        return
    await call.answer(texts.REPORT_MAKING)
    data = await asyncio.to_thread(build_workbook, report)
    name = file_name(report, ZoneInfo(config.timezone))
    log.info("Excel report %s made for %s", name, call.from_user.id)
    await bot.send_document(
        call.message.chat.id,
        BufferedInputFile(data, filename=name),
        caption=texts.REPORT_EXCEL_CAPTION.format(title=report.title, period=report.period),
    )
