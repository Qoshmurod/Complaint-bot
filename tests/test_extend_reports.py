"""Deadline extension (up to one month), colour bars and period reports.

Period reports go to the owner, super admins and report viewers in a private chat.
"""
import asyncio
import sqlite3
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from aiogram.methods import (
    BanChatMember,
    EditMessageReplyMarkup,
    EditMessageText,
    SendMessage,
)

from bot import texts
from bot.config import Config
from bot.db import Database, utcnow
from bot.keyboards import ExtendCb, PanelCb, ReportCb, StatusCb
from bot.services.report import (
    EXTENDED,
    GREEN,
    OPEN,
    RED,
    YELLOW,
    appeal_points,
    build_report,
    colour_bar,
    deadline_colour,
    period_bounds,
    period_report_text,
    render_report,
)
from tests.test_access import BOSS, OWNER, STRANGER, AccessHarness, private
from tests.test_dialog import OPERATOR
from tests.test_flow import GROUP, GROUP_CHAT, USER
from tests.test_stats import SAM, _appeal, _close, t

UTC = timezone.utc
CONFIG = Config(bot_token="x", admin_group_id=GROUP)


# --- colours with an extended deadline ---------------------------------------------
def test_extended_appeal_closed_by_its_new_deadline_is_green():
    created = t(1)
    due = created + timedelta(days=30)
    # Without the extension, closing on day 25 is late; with it, on time.
    assert deadline_colour(created, created + timedelta(days=25), t(31), 15) == YELLOW
    assert deadline_colour(created, created + timedelta(days=25), t(31), 15, due) == GREEN
    assert deadline_colour(created, due, t(31), 15, due) == GREEN  # exactly on time
    assert deadline_colour(created, due + timedelta(days=2), t(31), 15, due) == YELLOW
    # Still open on day 20: in progress, not overdue, because the deadline was extended.
    assert deadline_colour(created, None, created + timedelta(days=20), 15, due) == OPEN
    assert deadline_colour(created, None, due + timedelta(seconds=1), 15, due) == RED
    # Score against the new deadline: day 25 of 30 leaves 5 days -> 50 + 50 * 5/30.
    assert appeal_points(created, created + timedelta(days=25), t(31), 15, due) == pytest.approx(
        50 + 50 * 5 / 30
    )


def test_colour_bar_is_proportional_and_shows_every_colour():
    assert colour_bar(Counter({GREEN: 2, RED: 1})) == "🟩" * 7 + "🟥" * 3
    bar = colour_bar(Counter({GREEN: 98, YELLOW: 1, RED: 1}))
    assert len(bar) == 10 and bar.count("🟨") == 1 and bar.count("🟥") == 1
    assert colour_bar(Counter({OPEN: 3})) == "⬜" * 10
    assert colour_bar(Counter({EXTENDED: 2})) == ""  # extended alone is not a colour
    assert colour_bar(Counter()) == ""


# --- calendar periods ---------------------------------------------------------------
def _local(moment):
    return moment.astimezone(timezone(timedelta(hours=5))).strftime("%d.%m.%Y %H:%M")


@pytest.mark.parametrize(
    "period, previous, start, end",
    [
        ("w", False, "07.12.2026 00:00", None),  # Saturday 12 Dec: week from Monday 7 Dec
        ("w", True, "30.11.2026 00:00", "07.12.2026 00:00"),
        ("m", False, "01.12.2026 00:00", None),
        ("m", True, "01.11.2026 00:00", "01.12.2026 00:00"),
        ("h", False, "01.07.2026 00:00", None),
        ("h", True, "01.01.2026 00:00", "01.07.2026 00:00"),
        ("y", False, "01.01.2026 00:00", None),
        ("y", True, "01.01.2025 00:00", "01.01.2026 00:00"),
    ],
)
def test_period_bounds(period, previous, start, end):
    now = t(12, 5)  # 12 Dec 2026, 10:00 in Tashkent
    s, e = period_bounds(period, previous, now, CONFIG)
    assert _local(s) == start
    if end is None:
        assert e == now + timedelta(seconds=1)  # up to now
    else:
        assert _local(e) == end


def test_period_bounds_cross_the_new_year():
    now = datetime(2027, 1, 20, 5, tzinfo=UTC)
    s, e = period_bounds("m", True, now, CONFIG)
    assert (_local(s), _local(e)) == ("01.12.2026 00:00", "01.01.2027 00:00")
    s, e = period_bounds("h", True, now, CONFIG)
    assert (_local(s), _local(e)) == ("01.07.2026 00:00", "01.01.2027 00:00")
    with pytest.raises(ValueError):
        period_bounds("q", False, now, CONFIG)


# --- database --------------------------------------------------------------------------
def test_extend_deadline_once_only_while_open_and_on_time():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        now = utcnow()
        aid = await _appeal(db, created=now - timedelta(days=5))
        due = now + timedelta(days=25)
        latest = now + timedelta(days=10)
        updated = await db.extend_deadline(aid, due, by=7, latest=latest)
        assert updated.is_extended and updated.extended_by == 7
        assert updated.deadline(15) == due.replace(microsecond=0)
        # Only once.
        assert await db.extend_deadline(aid, due + timedelta(days=1), by=7, latest=latest) is None
        # Not after the usual deadline.
        late = await _appeal(db, created=now - timedelta(days=16))
        assert await db.extend_deadline(late, due, by=7, latest=now - timedelta(days=1)) is None
        # Not a closed appeal.
        closed = await _appeal(db, created=now - timedelta(days=2))
        await db.set_status(closed, "resolved")
        assert await db.extend_deadline(closed, due, by=7, latest=latest) is None
        rows = await db.appeals_between(now - timedelta(days=30), now + timedelta(seconds=1))
        assert [r.due_at is not None for r in rows] == [True, False, False]
        assert [r.status for r in rows] == ["new", "new", "resolved"]
        await db.close()

    asyncio.run(scenario())


def test_old_database_gets_extension_columns_and_viewer_role():
    async def scenario():
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "old.db")
            db = Database(path)
            await db.connect()
            await db.close()
            # Make it look like the previous version: no extension columns, old CHECK.
            con = sqlite3.connect(path)
            for col in ("due_at", "extended_by", "extended_at"):
                con.execute(f"ALTER TABLE appeals DROP COLUMN {col}")
            con.execute("DROP TABLE roles")
            con.execute(
                "CREATE TABLE roles (user_id INTEGER PRIMARY KEY, "
                "role TEXT NOT NULL CHECK (role IN ('operator','super')), name TEXT NOT NULL, "
                "granted_by INTEGER, granted_at TEXT NOT NULL)"
            )
            con.execute("INSERT INTO roles VALUES (5, 'super', 'Ali', 1, '2026-12-01T00:00:00+00:00')")
            con.commit()
            con.close()

            db = Database(path)
            await db.connect()
            aid = await _appeal(db)
            assert (await db.get_appeal(aid)).due_at is None
            assert (await db.get_role(5)).role == "super"  # kept
            await db.add_access_request(6, "Viewer", None)
            await db.grant_request(6, "viewer", 1)
            assert (await db.get_role(6)).role == "viewer"
            # Connecting again changes nothing.
            await db.close()
            db = Database(path)
            await db.connect()
            assert [r.role for r in await db.list_roles()] == ["super", "viewer"]
            await db.close()

    asyncio.run(scenario())


# --- extending in the control group -------------------------------------------------
def _header_markup(h):
    """Text and button data of the last header message/edit in the control group."""
    for c in reversed(h.session.calls):
        if isinstance(c, (SendMessage, EditMessageText)) and c.chat_id == GROUP and "Murojaat №" in (c.text or ""):
            markup = c.reply_markup
            return c.text, [b.callback_data for row in markup.inline_keyboard for b in row]
    raise AssertionError("no header")


def test_operator_extends_deadline_after_confirming():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(OPERATOR)
            a = await h.new_appeal()
            text, data = _header_markup(h)
            assert "⏰ <b>Muddat:</b>" in text and "uzaytirilgan" not in text
            assert f"ext:{a.id}:ask" in data

            # Someone without a role cannot extend.
            await h.click(ExtendCb(appeal_id=a.id, step="ask"), chat=GROUP_CHAT, user=STRANGER)
            assert texts.ACCESS_DENIED_POPUP in h.popups()

            await h.click(ExtendCb(appeal_id=a.id, step="ask"), chat=GROUP_CHAT, user=OPERATOR)
            confirm = [c for c in h.session.calls if isinstance(c, EditMessageReplyMarkup)][-1]
            labels = [b.text for row in confirm.reply_markup.inline_keyboard for b in row]
            assert labels[0].startswith("✅") and labels[1] == texts.BTN_EXTEND_NO
            assert (await h.db.get_appeal(a.id)).due_at is None  # nothing yet

            await h.click(ExtendCb(appeal_id=a.id, step="yes"), chat=GROUP_CHAT, user=OPERATOR)
            updated = await h.db.get_appeal(a.id)
            assert updated.due_at == a.created_at + timedelta(days=30)
            assert updated.extended_by == OPERATOR.id
            text, data = _header_markup(h)
            assert "uzaytirilgan" in text
            assert f"ext:{a.id}:ask" not in data  # once only
            assert any("muddati" in m and "uzaytirildi" in m for m in h.texts_to(USER.id))
            assert texts.EXTEND_DONE in h.popups()

            # A second press (old buttons) is refused.
            await h.click(ExtendCb(appeal_id=a.id, step="yes"), chat=GROUP_CHAT, user=OPERATOR)
            assert texts.EXTEND_REFUSED in h.popups()

            # Changing the status keeps the extended deadline in the header.
            await h.click(StatusCb(appeal_id=a.id, status="in_progress"), chat=GROUP_CHAT, user=OPERATOR)
            text, _ = _header_markup(h)
            assert "uzaytirilgan" in text

    asyncio.run(scenario())


def test_cannot_extend_after_the_usual_deadline_or_when_closed():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(OPERATOR)
            a = await h.new_appeal()
            old = (utcnow() - timedelta(days=16)).isoformat()
            await h.db.conn.execute("UPDATE appeals SET created_at = ? WHERE id = ?", (old, a.id))
            await h.db.conn.commit()
            await h.click(ExtendCb(appeal_id=a.id, step="yes"), chat=GROUP_CHAT, user=OPERATOR)
            assert (await h.db.get_appeal(a.id)).due_at is None
            assert texts.EXTEND_REFUSED in h.popups()

            b = await h.new_appeal()
            await h.click(StatusCb(appeal_id=b.id, status="resolved"), chat=GROUP_CHAT, user=OPERATOR)
            _, data = _header_markup(h)
            assert not any(d.startswith("ext:") for d in data)  # no button on a closed appeal
            await h.click(ExtendCb(appeal_id=b.id, step="yes"), chat=GROUP_CHAT, user=OPERATOR)
            assert (await h.db.get_appeal(b.id)).due_at is None

    asyncio.run(scenario())


# --- reports -----------------------------------------------------------------------------
async def _period_seed(db):
    await db.set_responsible("qsh", BOSS.id, "Ali Valiyev", None)
    now = t(12, 5)
    # Qashqadaryo, 20 Nov: extended to 30 days, closed on day 25 -> green, extended.
    aid = await _appeal(db, created=datetime(2026, 11, 20, 5, tzinfo=UTC), district="Koson tumani")
    await db.conn.execute(
        "UPDATE appeals SET due_at = ? WHERE id = ?",
        ((datetime(2026, 11, 20, 5, tzinfo=UTC) + timedelta(days=30)).isoformat(), aid),
    )
    await db.conn.commit()
    await _close(db, aid, datetime(2026, 12, 15, 5, tzinfo=UTC) - timedelta(days=0))
    await db.conn.execute(
        "UPDATE appeals SET closed_at = ? WHERE id = ?",
        ((datetime(2026, 11, 20, 5, tzinfo=UTC) + timedelta(days=25)).isoformat(), aid),
    )
    await db.conn.commit()
    # Qashqadaryo, 2 Dec: open, within the deadline. Samarqand, 3 Dec: rejected on time.
    await _appeal(db, created=t(2), district="Qarshi shahri")
    sid = await _appeal(db, region=SAM, district="Urgut tumani", created=t(3))
    await _close(db, sid, t(5), status="rejected")
    return now


def test_year_report_lists_republic_every_region_and_extensions():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        now = await _period_seed(db)
        text = await period_report_text(db, CONFIG, "y", False, now)
        assert "Yillik hisobot" in text and "01.01.2026" in text
        assert "Respublika bo'yicha:</b> 3 ta" in text
        assert "✅ Hal qilindi: 1 · ❌ Rad etildi: 1 · 🔎 Ko'rib chiqilmoqda: 1" in text
        # Republic: (58.3 + 93.3) / 2 -> 76.
        assert "🟢 2 · 🟡 0 · 🔴 0 · ⏳ 1 · ↗️ 1 — <b>⭐ 76 ball</b>" in text
        # Samarqand closed on day 2 (93) and ranks above Qashqadaryo (day 25 of 30: 58).
        assert "1. <b>Samarqand viloyati</b> — 1 ta (33%) — <b>⭐ 93</b>" in text
        assert "2. <b>Qashqadaryo viloyati</b> — 2 ta (67%) — <b>⭐ 58</b>" in text
        assert "–. Xorazm viloyati — 0 (murojaat kelmagan)" in text  # every region, zeros too
        assert "   • Koson tumani — 1 ta — ⭐ 58 · 🟢 1 · 🟡 0 · 🔴 0 · ⏳ 0 · ↗️ 1" in text
        assert "   • Qarshi shahri — 1 ta — ⭐ — · 🟢 0 · 🟡 0 · 🔴 0 · ⏳ 1" in text
        assert "• Urgut tumani — 1 ta" in text
        assert texts.REPORT_OVERDUE_TITLE not in text  # nothing overdue
        # Ali: the extended appeal counts as on time, the open one is in progress.
        assert "🟢 1 · 🟡 0 · 🔴 0 · ⏳ 1 · ↗️ 1 — <b>⭐ 58 ball</b>" in text
        assert "🟩" in text and "⬜" in text
        # Previous year: nothing.
        empty = await period_report_text(db, CONFIG, "y", True, now)
        assert "Respublika bo'yicha:</b> 0 ta" in empty
        await db.close()

    asyncio.run(scenario())


def test_weekly_format_is_unchanged_apart_from_the_bar():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        now = await _period_seed(db)
        report = await build_report(
            db, CONFIG, title="X", start=t(1), end=now, rating_start=t(1) - timedelta(days=90),
            rating_end=now, now=now,
        )
        text = render_report(report)
        assert "Jami murojaatlar:</b> 2 ta" in text and "Respublika" not in text
        assert "Xorazm" not in text  # the short report lists only regions with appeals
        await db.close()

    asyncio.run(scenario())


def test_private_report_only_for_owner_super_admins_and_viewers():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(OPERATOR, "op")
            await h.grant(BOSS, "super")
            await h.grant(STRANGER, "view")
            assert (await h.db.get_role(STRANGER.id)).role == "viewer"
            assert texts.ACCESS_GRANTED_VIEWER in h.texts_to(STRANGER.id)

            await h.private_text(OPERATOR, "/hisobot")
            assert h.texts_to(OPERATOR.id)[-1] == texts.REPORT_PRIVATE_DENIED
            for user in (OWNER, BOSS, STRANGER):
                await h.private_text(user, "/hisobot")
                assert h.texts_to(user.id)[-1] == texts.REPORT_MENU

            await h.click(ReportCb(period="m", prev=0), chat=private(STRANGER), user=STRANGER)
            report = h.texts_to(STRANGER.id)[-1]
            assert "Oylik hisobot" in report and "Respublika bo'yicha" in report

            # A date range works too.
            await h.private_text(OWNER, "/hisobot 01.01.2026 31.12.2026")
            assert "Respublika bo'yicha" in h.texts_to(OWNER.id)[-1]
            await h.private_text(OWNER, "/hisobot 31.12.2026")
            assert h.texts_to(OWNER.id)[-1] == texts.REPORT_BAD_ARGS

            # A viewer has no rights in the control group.
            a = await h.new_appeal()
            await h.click(StatusCb(appeal_id=a.id, status="resolved"), chat=GROUP_CHAT, user=STRANGER)
            assert (await h.db.get_appeal(a.id)).status == "new"

            # The owner removes the viewer: no ban from the group, access ends at once.
            await h.owner_click(PanelCb(action="del", uid=STRANGER.id))
            await h.owner_click(PanelCb(action="yes", uid=STRANGER.id))
            assert await h.db.get_role(STRANGER.id) is None
            assert not any(
                isinstance(c, BanChatMember) and c.user_id == STRANGER.id for c in h.session.calls
            )
            await h.click(ReportCb(period="m", prev=0), chat=private(STRANGER), user=STRANGER)
            assert texts.REPORT_PRIVATE_DENIED in h.popups()

    asyncio.run(scenario())


def test_panel_shows_viewer_without_change_button():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(STRANGER, "view")
            await h.private_text(OWNER, "/adminlar")
            panel = [c for c in h.session.calls if isinstance(c, SendMessage) and c.chat_id == OWNER.id][-1]
            assert "Hisobot ko'ruvchi" in panel.text
            data = [b.callback_data for row in panel.reply_markup.inline_keyboard for b in row]
            assert data == [f"pnl:del:{STRANGER.id}"]
            # The change button cannot turn a viewer into an operator either.
            await h.owner_click(PanelCb(action="chg", uid=STRANGER.id))
            assert (await h.db.get_role(STRANGER.id)).role == "viewer"

    asyncio.run(scenario())


def test_private_report_is_off_in_legacy_mode():
    async def scenario():
        async with AccessHarness(owner_id=None) as h:
            await h.private_text(OWNER, "/hisobot")
            assert h.texts_to(OWNER.id)[-1] == texts.ACCESS_OFF

    asyncio.run(scenario())
