"""Excel (.xlsx) period reports for the owner, super admins and report viewers."""
import asyncio
from io import BytesIO
from zoneinfo import ZoneInfo

from aiogram.methods import AnswerCallbackQuery, SendDocument, SendMessage
from openpyxl import load_workbook

from bot import texts
from bot.db import Database
from bot.keyboards import ExcelCb, PanelCb, ReportCb
from bot.regions import REGIONS
from bot.services.excel import build_workbook, file_name
from bot.services.report import period_report
from tests.test_access import BOSS, OWNER, STRANGER, AccessHarness, private
from tests.test_dialog import OPERATOR
from tests.test_extend_reports import CONFIG, _period_seed
from tests.test_flow import GROUP, GROUP_CHAT


def _rows(ws):
    return [list(r) for r in ws.iter_rows(values_only=True)]


def test_workbook_has_regions_districts_and_rating():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        now = await _period_seed(db)
        # A name that looks like a formula must stay plain text.
        await db.set_responsible("sam", 555, '=HYPERLINK("http://x")', None)
        report = await period_report(db, CONFIG, "y", False, now)
        wb = load_workbook(BytesIO(build_workbook(report)))
        assert wb.sheetnames == ["Umumiy", "Viloyatlar", "Tumanlar", "Reyting"]

        summary = _rows(wb["Umumiy"])
        assert ["Respublika bo'yicha jami murojaatlar", 3] in summary
        assert ["Hal qilindi", 1] in summary and ["Rad etildi", 1] in summary
        assert ["Muddatida yopilgan", 2] in summary and ["Uzaytirilgan", 1] in summary
        assert ["Respublika balli (0–100)", 76] in summary
        assert wb["Umumiy"]._charts  # pie chart of the deadline colours

        names = {name for name, _ in REGIONS.values()}
        region_rows = [r for r in _rows(wb["Viloyatlar"]) if r and r[1] in names]
        assert len(region_rows) == 14  # every region, zeros too
        regions = {r[1]: r for r in region_rows}
        # Ranked by score: Samarqand (93) first, Qashqadaryo (58) second, empty ones after.
        assert [r[1] for r in region_rows[:2]] == ["Samarqand viloyati", "Qashqadaryo viloyati"]
        qsh = regions["Qashqadaryo viloyati"]
        assert qsh[0] == 2 and qsh[2] == 2 and abs(qsh[3] - 2 / 3) < 1e-9
        assert qsh[4:9] == [1, 0, 0, 1, 1]  # on time, late, overdue, in progress, extended
        assert qsh[9] == 58
        assert regions["Xorazm viloyati"][0] == "—" and regions["Xorazm viloyati"][2] == 0
        total = [r for r in _rows(wb["Viloyatlar"]) if r and r[1] == "Respublika bo'yicha"][0]
        assert total[2] == 3
        assert wb["Viloyatlar"]._charts

        districts = [r for r in _rows(wb["Tumanlar"]) if r and r[1] in names]
        # Ranked across the republic: Urgut (93), Koson (58), Qarshi (not scored yet).
        assert [r[2] for r in districts] == ["Urgut tumani", "Koson tumani", "Qarshi shahri"]
        assert districts[1] == [2, "Qashqadaryo viloyati", "Koson tumani", 1, 0.5, 1 / 3,
                                1, 0, 0, 0, 1, 58]
        assert districts[2][-1] == "—"

        rating = _rows(wb["Reyting"])
        ali = [r for r in rating if r and r[1] == "Ali Valiyev"][0]
        assert ali[3:8] == [1, 0, 0, 1, 1] and ali[9] == 58
        tricky = [c for row in wb["Reyting"].iter_rows() for c in row if c.value == '=HYPERLINK("http://x")']
        assert tricky and tricky[0].data_type == "s"

        assert file_name(report, ZoneInfo(CONFIG.timezone)) == "hisobot_01.01.2026-12.12.2026.xlsx"
        await db.close()

    asyncio.run(scenario())


def test_empty_period_still_gives_a_workbook():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        now = await _period_seed(db)
        report = await period_report(db, CONFIG, "y", True, now)
        wb = load_workbook(BytesIO(build_workbook(report)))
        assert ["Respublika bo'yicha jami murojaatlar", 0] in _rows(wb["Umumiy"])
        assert ["Bu davrda murojaat kelmagan"] == [c for c in _rows(wb["Tumanlar"])[4] if c]
        assert file_name(report, ZoneInfo(CONFIG.timezone)) == "hisobot_01.01.2025-31.12.2025.xlsx"
        await db.close()

    asyncio.run(scenario())


def _documents(h, chat_id):
    return [c for c in h.session.calls if isinstance(c, SendDocument) and c.chat_id == chat_id]


def _last_markup(h, chat_id):
    sent = [c for c in h.session.calls if isinstance(c, SendMessage) and c.chat_id == chat_id]
    return sent[-1].reply_markup


def test_excel_button_under_private_reports_and_rights_checked_on_press():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(OPERATOR, "op")
            await h.grant(STRANGER, "view")
            await h.new_appeal()

            # Period button -> text report with an Excel button under it.
            await h.click(ReportCb(period="m", prev=0), chat=private(STRANGER), user=STRANGER)
            kb = _last_markup(h, STRANGER.id)
            data = kb.inline_keyboard[0][0].callback_data
            assert kb.inline_keyboard[0][0].text == texts.BTN_EXCEL
            assert ExcelCb.unpack(data) == ExcelCb(period="m", prev=0)

            await h.click(ExcelCb(period="m", prev=0), chat=private(STRANGER), user=STRANGER)
            doc = _documents(h, STRANGER.id)[-1]
            assert doc.document.filename.startswith("hisobot_") and doc.document.filename.endswith(".xlsx")
            assert "Oylik hisobot" in doc.caption
            wb = load_workbook(BytesIO(doc.document.data))
            assert ["Respublika bo'yicha jami murojaatlar", 1] in _rows(wb["Umumiy"])

            # Date range -> its own Excel button.
            await h.private_text(OWNER, "/hisobot 01.01.2026 31.12.2026")
            data = _last_markup(h, OWNER.id).inline_keyboard[0][0].callback_data
            assert ExcelCb.unpack(data) == ExcelCb(period="d", a="20260101", b="20261231")
            await h.click(ExcelCb.unpack(data), chat=private(OWNER), user=OWNER)
            assert _documents(h, OWNER.id)[-1].document.filename == "hisobot_01.01.2026-31.12.2026.xlsx"

            # A forged range longer than a year is ignored.
            before = len(_documents(h, OWNER.id))
            await h.click(ExcelCb(period="d", a="20200101", b="20261231"), chat=private(OWNER), user=OWNER)
            assert len(_documents(h, OWNER.id)) == before

            # Operators get no file; a removed viewer loses it at once.
            await h.click(ExcelCb(period="y", prev=0), chat=private(OPERATOR), user=OPERATOR)
            assert not _documents(h, OPERATOR.id)
            await h.owner_click(PanelCb(action="del", uid=STRANGER.id))
            await h.owner_click(PanelCb(action="yes", uid=STRANGER.id))
            count = len(_documents(h, STRANGER.id))
            await h.click(ExcelCb(period="m", prev=0), chat=private(STRANGER), user=STRANGER)
            assert len(_documents(h, STRANGER.id)) == count
            assert texts.REPORT_PRIVATE_DENIED in h.popups()

    asyncio.run(scenario())


def test_super_admin_gets_excel_but_not_in_a_group():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            await h.click(ExcelCb(period="w", prev=1), chat=private(BOSS), user=BOSS)
            assert _documents(h, BOSS.id)
            await h.click(ExcelCb(period="w", prev=1), chat=GROUP_CHAT, user=BOSS)
            assert not _documents(h, GROUP)
            assert any(isinstance(c, AnswerCallbackQuery) for c in h.session.calls)

    asyncio.run(scenario())
