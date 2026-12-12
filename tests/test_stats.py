"""Responsible persons, deadline colours, weekly report and its scheduler."""
import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from aiogram.enums import ChatMemberStatus
from aiogram.methods import EditMessageText, GetChatMember, SendMessage
from aiogram.types import ChatMemberAdministrator, ChatMemberMember, Update, User

from bot import texts
from bot.config import Config, _hhmm
from bot.db import Database
from bot.keyboards import ConfirmCb, ConsentCb, DistrictCb, MasulCb, RegionCb, StatusCb, TypeCb
from bot.regions import find_region
from bot.services import report as report_mod
from bot.services.report import (
    GREEN,
    OPEN,
    RED,
    YELLOW,
    appeal_points,
    build_report,
    deadline_colour,
    latest_trigger,
    render_report,
    split_message,
    weekly_period,
    weekly_tick,
)
from tests.test_flow import ADMIN, GROUP, GROUP_CHAT, USER, FakeSession, Harness

UTC = timezone.utc
QSH, SAM = "Qashqadaryo viloyati", "Samarqand viloyati"
BOSS = User(id=555001, is_bot=False, first_name="Ali", last_name="Valiyev", username="ali_v")
CLERK = User(id=555002, is_bot=False, first_name="Karim")
OTHER = User(id=555003, is_bot=False, first_name="Zarina", last_name="Q")


def t(day, hour=10, minute=0, second=0):
    """A UTC moment in December 2026."""
    return datetime(2026, 12, day, hour, minute, second, tzinfo=UTC)


# --- outcomes (green / yellow / red / in progress) and the closure score ---------------
@pytest.mark.parametrize(
    "closed_after, now_after, expected",
    [
        # closed: measured at closing time, whenever the report is made
        (timedelta(days=15), timedelta(days=40), GREEN),  # exactly at the deadline
        (timedelta(days=15, seconds=1), timedelta(days=40), YELLOW),  # closed late
        (timedelta(days=30), timedelta(days=40), YELLOW),  # closed very late: still done
        (timedelta(days=1), timedelta(days=2), GREEN),
        # still open: measured now
        (None, timedelta(days=15), OPEN),  # deadline not passed yet
        (None, timedelta(days=15, seconds=1), RED),  # overdue and not done
        (None, timedelta(days=40), RED),
    ],
)
def test_deadline_colour_boundaries(closed_after, now_after, expected):
    created = t(1)
    closed = created + closed_after if closed_after is not None else None
    assert deadline_colour(created, closed, created + now_after, 15) == expected


def test_deadline_colour_custom_deadline():
    created = t(1)
    assert deadline_colour(created, created + timedelta(days=10), t(30), 10) == GREEN
    assert deadline_colour(created, created + timedelta(days=10, seconds=1), t(30), 10) == YELLOW


@pytest.mark.parametrize(
    "closed_after, expected",
    [
        (timedelta(0), 100),  # closed at once
        (timedelta(days=7, hours=12), 75),  # half the time left
        (timedelta(days=12), 60),
        (timedelta(days=15), 50),  # on the last minute
        (timedelta(days=15, seconds=1), 40),  # late, first day
        (timedelta(days=16), 40),
        (timedelta(days=16, seconds=1), 35),  # second day late
        (timedelta(days=20), 20),  # 5 days late
        (timedelta(days=21), 15),
        (timedelta(days=22), 10),  # never below 10 once closed
        (timedelta(days=60), 10),
    ],
)
def test_closure_score_rewards_closing_early(closed_after, expected):
    created = t(1)
    assert appeal_points(created, created + closed_after, t(30), 15) == pytest.approx(expected)


def test_closure_score_for_open_appeals():
    created = t(1)
    assert appeal_points(created, None, created + timedelta(days=15), 15) is None  # in progress
    assert appeal_points(created, None, created + timedelta(days=15, seconds=1), 15) == 0


# --- database: assignment and closed_at ------------------------------------------
async def _appeal(db, region=QSH, district="Qarshi shahri", created=None):
    a = await db.create_appeal(
        user_id=USER.id, is_anonymous=True, region=region, district=district,
        body="Murojaat matni yetarlicha uzun.", full_name=None, phone=None, attachments=[],
    )
    if created is not None:
        await db.conn.execute(
            "UPDATE appeals SET created_at = ?, updated_at = ? WHERE id = ?",
            (created.isoformat(), created.isoformat(), a.id),
        )
        await db.conn.commit()
    return a.id


async def _close(db, appeal_id, when, status="resolved"):
    await db.set_status(appeal_id, status)
    await db.conn.execute(
        "UPDATE appeals SET closed_at = ? WHERE id = ?", (when.isoformat(), appeal_id)
    )
    await db.conn.commit()


def test_new_appeals_are_assigned_to_region_responsible():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        old = await _appeal(db)  # before anyone is responsible
        assert (await db.get_appeal(old)).assigned_to is None

        assigned, moved = await db.set_responsible("qsh", BOSS.id, "Ali Valiyev", ADMIN.id)
        assert (assigned, moved) == (1, 0)  # the old appeal is picked up too
        a = await db.get_appeal(old)
        assert a.assigned_to == BOSS.id and a.assigned_at is not None

        new = await db.get_appeal(await _appeal(db))
        assert new.assigned_to == BOSS.id
        other = await db.get_appeal(await _appeal(db, region=SAM, district="Urgut tumani"))
        assert other.assigned_to is None  # no responsible in Samarqand

        resp = await db.list_responsibles()
        assert resp["qsh"].user_id == BOSS.id and resp["qsh"].name == "Ali Valiyev"
        await db.close()

    asyncio.run(scenario())


def test_new_responsible_takes_open_appeals_closed_stay():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        await db.set_responsible("qsh", BOSS.id, "Ali", None)
        open_id = await _appeal(db)
        closed_id = await _appeal(db)
        await db.set_status(closed_id, "resolved")

        assigned, moved = await db.set_responsible("qsh", CLERK.id, "Karim", None)
        assert (assigned, moved) == (0, 1)
        assert (await db.get_appeal(open_id)).assigned_to == CLERK.id
        assert (await db.get_appeal(closed_id)).assigned_to == BOSS.id

        assert await db.remove_responsible("qsh")
        assert not await db.remove_responsible("qsh")
        assert (await db.get_appeal(await _appeal(db))).assigned_to is None
        assert (await db.get_appeal(open_id)).assigned_to == CLERK.id  # kept
        await db.close()

    asyncio.run(scenario())


def test_closed_at_follows_status():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        aid = await _appeal(db)
        await db.set_status(aid, "in_progress")
        assert (await db.get_appeal(aid)).closed_at is None
        await db.set_status(aid, "resolved")
        first = (await db.get_appeal(aid)).closed_at
        assert first is not None
        await db.conn.execute(
            "UPDATE appeals SET closed_at = ? WHERE id = ?", (t(2).isoformat(), aid)
        )
        await db.conn.commit()
        await db.set_status(aid, "rejected")  # closed -> closed keeps the first time
        assert (await db.get_appeal(aid)).closed_at == t(2)
        await db.set_status(aid, "in_progress")  # reopened
        assert (await db.get_appeal(aid)).closed_at is None
        await db.close()

    asyncio.run(scenario())


def test_old_database_gets_assignment_columns(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE appeals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            is_anonymous INTEGER NOT NULL, region TEXT NOT NULL, district TEXT NOT NULL,
            full_name TEXT, phone TEXT, body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'new'
                CHECK (status IN ('new','accepted','in_progress','info_needed','resolved','rejected')),
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, group_message_id INTEGER);
        INSERT INTO appeals VALUES (1, 5, 1, 'Qashqadaryo viloyati', 'Koson tumani', NULL, NULL,
            'body', 'resolved', '2026-11-01T10:00:00+00:00', '2026-11-20T10:00:00+00:00', 77);
        INSERT INTO appeals VALUES (2, 5, 1, 'Qashqadaryo viloyati', 'Koson tumani', NULL, NULL,
            'body', 'accepted', '2026-11-02T10:00:00+00:00', '2026-11-03T10:00:00+00:00', 78);
        """
    )
    con.commit()
    con.close()

    async def scenario():
        db = Database(str(path))
        await db.connect()
        closed, open_ = await db.get_appeal(1), await db.get_appeal(2)
        assert closed.closed_at == datetime(2026, 11, 20, 10, tzinfo=UTC)
        assert open_.closed_at is None and open_.assigned_to is None
        await db.set_responsible("qsh", BOSS.id, "Ali", None)
        await db.close()
        await db.connect()  # second start: nothing left to migrate, data kept
        assert (await db.get_appeal(1)).assigned_to == BOSS.id
        assert (await db.get_appeal(2)).assigned_to == BOSS.id
        await db.close()

    asyncio.run(scenario())


def test_find_region():
    assert find_region("qsh") == "qsh"
    assert find_region("Qashqadaryo") == "qsh"
    assert find_region("farg‘ona") == "fer"
    assert find_region("toshkent") is None  # city and region: ambiguous
    assert find_region("toshkent sh") == "tsh"
    assert find_region("xyz") is None


# --- report ----------------------------------------------------------------------
CONFIG = Config(bot_token="x", admin_group_id=GROUP)


async def _seed(db):
    """Qashqadaryo: Ali; Samarqand: Karim; Navoiy: Zarina (nothing rated); Buxoro: nobody."""
    await db.set_responsible("qsh", BOSS.id, "Ali Valiyev (@ali_v)", None)
    await db.set_responsible("sam", CLERK.id, "Karim", None)
    await db.set_responsible("nav", OTHER.id, "Zarina <Q>", None)
    now = t(14, 4)  # Monday 09:00 in Tashkent
    # Qashqadaryo, received 1-3 Nov: green, green, yellow
    for day, closed_after in ((1, 10), (2, 15), (3, 17)):
        aid = await _appeal(db, created=t(day) - timedelta(days=30), district="Qarshi shahri")
        await _close(db, aid, t(day) - timedelta(days=30 - closed_after))
    # Samarqand: one red (open, 20 days old), one green
    await _appeal(db, region=SAM, district="Urgut tumani", created=now - timedelta(days=20))
    aid = await _appeal(db, region=SAM, district="Urgut tumani", created=now - timedelta(days=25))
    await _close(db, aid, now - timedelta(days=24))
    # Navoiy: fresh, still within the deadline
    await _appeal(db, region="Navoiy viloyati", district="Karmana tumani", created=t(1))
    # Buxoro: nobody assigned, red
    await _appeal(db, region="Buxoro viloyati", district="Olot tumani", created=t(10) - timedelta(days=30))
    # Last week (7-13 Dec local): three in Qashqadaryo (two districts), one in Samarqand
    for day, district in ((8, "Koson tumani"), (9, "Koson tumani"), (12, "Qarshi shahri")):
        await _appeal(db, created=t(day), district=district)
    await _appeal(db, region=SAM, district="Urgut tumani", created=t(13, 18, 59))  # 23:59 local
    await _appeal(db, region=SAM, district="Urgut tumani", created=t(13, 19))  # Monday 00:00 local
    return now


def test_weekly_report_contents():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        now = await _seed(db)
        trigger = latest_trigger(now, CONFIG)
        start, end = weekly_period(trigger, CONFIG)
        assert (start, end) == (t(6, 19), t(13, 19))  # Mon 7 Dec 00:00 .. Mon 14 Dec 00:00
        rep = await build_report(
            db, CONFIG, title="Haftalik hisobot", start=start, end=end,
            rating_start=end - timedelta(days=90), rating_end=end, now=now,
        )
        assert rep.total == 4
        assert rep.by_district[QSH] == {"Koson tumani": 2, "Qarshi shahri": 1}
        assert rep.by_district[SAM] == {"Urgut tumani": 1}
        assert rep.period == "07.12.2026 – 13.12.2026"

        # Ranking by the closure score. Ali: closed on day 10 (66.7), 15 (50) and 17
        # (2 days late, 35) -> 51. Karim: closed on day 1 (96.7), one open overdue (0) -> 48.
        assert [(s.name, s.score) for s in rep.scores] == [
            ("Ali Valiyev (@ali_v)", 51), ("Karim", 48),
        ]
        ali = rep.scores[0].counts
        # Ali also has last week's 3 fresh appeals, still within the deadline.
        assert (ali[GREEN], ali[YELLOW], ali[RED], ali[OPEN]) == (2, 1, 0, 3)
        karim = rep.scores[1].counts
        assert (karim[GREEN], karim[RED], karim[OPEN]) == (1, 1, 1)
        assert [s.name for s in rep.not_rated] == ["Zarina <Q>"]
        assert [(s.region, s.counts[RED]) for s in rep.unassigned] == [("Buxoro viloyati", 1)]

        text = render_report(rep)
        assert "Jami murojaatlar:</b> 4 ta" in text
        assert "1. <b>Qashqadaryo viloyati</b> — 3 ta — <b>⭐ —</b>" in text  # nothing due yet
        assert "   • Koson tumani — 2 ta — ⭐ — · 🟢 0 · 🟡 0 · 🔴 0 · ⏳ 2" in text
        assert text.index("Qashqadaryo viloyati</b> — 3") < text.index("Samarqand viloyati</b> — 1")
        assert "1. <b>Ali Valiyev (@ali_v)</b> — Qashqadaryo viloyati" in text
        assert "🟢 2 · 🟡 1 · 🔴 0 · ⏳ 3 — <b>⭐ 51 ball</b>" in text
        assert texts.REPORT_SCORE_NOTE in text
        assert "Zarina &lt;Q&gt;" in text  # names are escaped
        assert "Buxoro viloyati: 🟢 0 · 🟡 0 · 🔴 1 · ⏳ 0" in text
        assert "Muddat: 15 kun" in text
        await db.close()

    asyncio.run(scenario())


def test_empty_report_still_renders():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        rep = await build_report(
            db, CONFIG, title="X", start=t(1), end=t(8),
            rating_start=t(1), rating_end=t(8), now=t(9),
        )
        text = render_report(rep)
        assert "Jami murojaatlar:</b> 0 ta" in text and texts.REPORT_NO_RESPONSIBLES in text
        await db.close()

    asyncio.run(scenario())


def test_split_message_respects_telegram_limit():
    lines = [f"<b>Line {i}</b> — Qashqadaryo viloyati 🟢🟡🔴" for i in range(400)]
    text = "\n".join(lines)
    parts = split_message(text)
    assert len(parts) > 1
    assert all(len(p.encode("utf-16-le")) // 2 <= 4096 for p in parts)
    assert "\n".join(parts) == text  # nothing lost, cut only between lines
    assert split_message("short") == ["short"]
    huge = "x" * 9000
    assert all(len(p) <= 4096 for p in split_message(huge))
    assert "".join(split_message(huge)) == huge


# --- scheduler ------------------------------------------------------------------
def test_latest_trigger_is_monday_morning_tashkent():
    # Monday 14 Dec 2026, 09:00 Tashkent = 04:00 UTC
    assert latest_trigger(t(14, 4), CONFIG) == t(14, 4)
    assert latest_trigger(t(14, 3, 59), CONFIG) == t(7, 4)  # 08:59: still last week's
    assert latest_trigger(t(17, 12), CONFIG) == t(14, 4)  # Thursday
    # Sunday 13 Dec 23:30 local (18:30 UTC) belongs to the 7 Dec trigger.
    assert latest_trigger(t(13, 18, 30), CONFIG) == t(7, 4)
    friday = Config(
        bot_token="x", admin_group_id=GROUP, weekly_report_weekday=4, weekly_report_time="18:30"
    )
    assert latest_trigger(t(17, 12), friday) == t(11, 13, 30)
    assert _hhmm("9:5") == "09:05"
    with pytest.raises(RuntimeError):
        _hhmm("25:00")


class GroupSession(FakeSession):
    """FakeSession that knows who is a group admin."""

    def __init__(self, admins=(ADMIN.id,), fail_send=False):
        super().__init__()
        self.admins = set(admins)
        self.fail_send = fail_send
        self.known = {u.id: u for u in (ADMIN, BOSS, CLERK, OTHER, USER)}

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetChatMember):
            self.calls.append(method)
            user = self.known.get(method.user_id) or User(
                id=method.user_id, is_bot=False, first_name="?"
            )
            if method.user_id in self.admins:
                # model_construct: the required permission fields differ between
                # aiogram versions; only status and user matter here.
                return ChatMemberAdministrator.model_construct(
                    status=ChatMemberStatus.ADMINISTRATOR, user=user
                )
            return ChatMemberMember(user=user)
        if self.fail_send and isinstance(method, SendMessage):
            raise RuntimeError("network down")
        return await super().make_request(bot, method, timeout)


class StatsHarness(Harness):
    def __init__(self, **kw):
        super().__init__()
        self.session = GroupSession(**kw)
        self.bot = type(self.bot)("42:TEST", session=self.session)

    async def group(self, text, user=ADMIN, reply_to=None):
        reply = self._message(chat=GROUP_CHAT, user=reply_to, text="salom") if reply_to else None
        msg = self._message(chat=GROUP_CHAT, user=user, text=text, reply_to_message=reply)
        await self.dp.feed_update(self.bot, Update(update_id=next(self.ids), message=msg))

    def group_texts(self):
        return [
            c.text for c in self.session.calls
            if isinstance(c, (SendMessage, EditMessageText)) and getattr(c, "chat_id", None) == GROUP
        ]


def test_weekly_tick_sends_once_and_skips_stale():
    async def scenario():
        async with StatsHarness() as h:
            await _seed(h.db)
            now = t(14, 4, 1)
            assert await weekly_tick(h.bot, h.config, h.db, now) is True
            sent = h.group_texts()
            assert len(sent) == 1 and "Haftalik hisobot" in sent[0]
            assert "07.12.2026 – 13.12.2026" in sent[0]
            # Same week again (next check a minute later, or after a restart): nothing.
            assert await weekly_tick(h.bot, h.config, h.db, now + timedelta(minutes=1)) is False
            assert await weekly_tick(h.bot, h.config, h.db, t(16, 9)) is False
            assert len(h.group_texts()) == 1
            # Next Monday, bot down until Tuesday: that week is skipped, not posted late.
            assert await weekly_tick(h.bot, h.config, h.db, t(22, 4)) is False
            assert len(h.group_texts()) == 1
            assert await h.db.get_setting(report_mod.WEEKLY_KEY) == "2026-12-21"

    asyncio.run(scenario())


def test_weekly_tick_retries_after_failed_send():
    async def scenario():
        async with StatsHarness(fail_send=True) as h:
            with pytest.raises(RuntimeError):
                await weekly_tick(h.bot, h.config, h.db, t(14, 4, 1))
            assert await h.db.get_setting(report_mod.WEEKLY_KEY) is None
            h.session.fail_send = False
            assert await weekly_tick(h.bot, h.config, h.db, t(14, 5)) is True

    asyncio.run(scenario())


# --- group commands -------------------------------------------------------------
def test_masul_reply_then_pick_region_assigns():
    async def scenario():
        async with StatsHarness() as h:
            await h.group("/masul", reply_to=BOSS)
            pick = h.group_texts()[-1]
            assert "Ali Valiyev (@ali_v)" in pick and "qaysi viloyat" in pick
            await h.click(MasulCb(code="qsh", uid=BOSS.id), chat=GROUP_CHAT, user=ADMIN)
            assert "Qashqadaryo viloyati</b> mas'uli: <b>Ali Valiyev (@ali_v)" in h.group_texts()[-1]
            resp = await h.db.list_responsibles()
            assert resp["qsh"].user_id == BOSS.id

            # A citizen's new appeal in Qashqadaryo goes to Ali automatically.
            await h.text("/start")
            await h.click(ConsentCb(agree="1"))
            await h.text(texts.BTN_NEW)
            await h.click(RegionCb(code="qsh"))
            await h.click(DistrictCb(code="qsh", idx=0))
            await h.click(TypeCb(kind="anon"))
            await h.text("Mahalla raisi pora talab qilmoqda, 2026-yil dekabr.")
            await h.text(texts.BTN_DONE)
            await h.click(ConfirmCb(action="send"))
            (a,) = await h.db.list_user_appeals(USER.id)
            assert a.assigned_to == BOSS.id and a.closed_at is None
            await h.click(StatusCb(appeal_id=a.id, status="resolved"), chat=GROUP_CHAT, user=ADMIN)
            assert (await h.db.get_appeal(a.id)).closed_at is not None

    asyncio.run(scenario())


def test_masul_direct_forms_and_removal():
    async def scenario():
        async with StatsHarness() as h:
            await h.group("/masul samarqand", reply_to=CLERK)
            assert (await h.db.list_responsibles())["sam"].user_id == CLERK.id
            await h.group(f"/masul nav {OTHER.id}")
            resp = await h.db.list_responsibles()
            assert resp["nav"].user_id == OTHER.id and resp["nav"].name == "Zarina Q"
            await h.group("/masul qsh")  # no reply, no id
            assert "Kimni belgilash kerak" in h.group_texts()[-1]
            await h.group("/masul xyz", reply_to=BOSS)
            assert "Viloyat topilmadi" in h.group_texts()[-1]
            await h.group("/masul")  # list
            listing = h.group_texts()[-1]
            assert "Samarqand viloyati (<code>sam</code>): Karim" in listing
            assert "Buxoro viloyati (<code>bux</code>): <i>belgilanmagan</i>" in listing
            await h.group("/masul_ochir sam")
            assert "sam" not in await h.db.list_responsibles()
            assert "olib tashlandi" in h.group_texts()[-1]

    asyncio.run(scenario())


def test_masul_needs_group_admin():
    async def scenario():
        async with StatsHarness() as h:
            await h.group("/masul qsh", user=CLERK, reply_to=CLERK)
            assert h.group_texts()[-1] == texts.MASUL_ADMINS_ONLY
            await h.group("/masul_ochir qsh", user=CLERK)
            assert h.group_texts()[-1] == texts.MASUL_ADMINS_ONLY
            # A keyboard button pressed by a non-admin is refused too.
            await h.click(MasulCb(code="qsh", uid=CLERK.id), chat=GROUP_CHAT, user=CLERK)
            assert await h.db.list_responsibles() == {}
            # Elsewhere (private chat) the command does nothing.
            await h.text("/masul qsh")
            assert await h.db.list_responsibles() == {}

    asyncio.run(scenario())


def test_hisobot_on_demand():
    async def scenario():
        async with StatsHarness() as h:
            await h.db.set_responsible("qsh", BOSS.id, "Ali", None)
            await _appeal(h.db)  # now: inside "last 7 days"
            await h.group("/hisobot", user=CLERK)  # any group member may ask
            text = h.group_texts()[-1]
            assert "Murojaatlar hisoboti" in text and "Jami murojaatlar:</b> 1 ta" in text
            assert "⏳ 1" in text

            await h.group("/hisobot 01.12.2026 31.12.2026")
            text = h.group_texts()[-1]
            assert "01.12.2026 – 31.12.2026" in text
            await h.group("/hisobot 31.12.2026 01.12.2026")
            assert h.group_texts()[-1] == texts.REPORT_BAD_ARGS
            await h.group("/hisobot 01.01.2025 31.12.2026")
            assert "366 kundan" in h.group_texts()[-1]

            before = len(h.session.calls)
            await h.text("/hisobot")  # private chat: no report
            assert not any(
                isinstance(c, SendMessage) and "hisoboti" in (c.text or "")
                for c in h.session.calls[before:]
            )

    asyncio.run(scenario())


def test_masul_reply_to_appeal_header_is_not_sent_to_citizen():
    """/masul as a Reply must never reach the dialog handler (operator -> citizen)."""
    async def scenario():
        async with StatsHarness() as h:
            await h.group("/masul qsh", reply_to=BOSS)
            assert not h.session.sent_to(USER.id)

    asyncio.run(scenario())
