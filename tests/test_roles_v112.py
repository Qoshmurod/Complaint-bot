"""Roles, TZ v1.12: super admins manage operators and report viewers, the owner has
every right, and a regional responsible person gets the report of their own region.
"""
import asyncio
from io import BytesIO

from aiogram.methods import BanChatMember, EditMessageText, SendDocument, SendMessage
from aiogram.types import User
from openpyxl import load_workbook

from bot import texts
from bot.keyboards import AccessCb, ExcelCb, ExtendCb, PanelCb, ReportCb, StatusCb
from tests.test_access import BOSS, NOBODY, OWNER, STRANGER, AccessHarness, private
from tests.test_dialog import OPERATOR
from tests.test_flow import GROUP, GROUP_CHAT
from tests.test_stats import QSH, SAM, _appeal

SUPER2 = User(id=555000555, is_bot=False, first_name="Bobur", last_name="Super")
NEWBIE = User(id=666000666, is_bot=False, first_name="Yangi", last_name="Xodim")


def _sent(h, chat_id):
    return [c for c in h.session.calls if isinstance(c, SendMessage) and c.chat_id == chat_id]


def _data(markup) -> list[str]:
    if markup is None:
        return []
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def _documents(h, chat_id):
    return [c for c in h.session.calls if isinstance(c, SendDocument) and c.chat_id == chat_id]


def _rows(ws):
    return [[c for c in row] for row in ws.iter_rows(values_only=True)]


# --- super admin gives and takes away operator and report viewer roles ----------------
def test_request_reaches_owner_and_super_admins_super_gets_no_super_button():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            await h.grant(SUPER2, "super")
            await h.private_text(STRANGER, "/admin")
            assert texts.ACCESS_SENT in h.texts_to(STRANGER.id)
            owner_kb = _data(_sent(h, OWNER.id)[-1].reply_markup)
            assert f"acc:super:{STRANGER.id}" in owner_kb
            for admin in (BOSS, SUPER2):
                msg = _sent(h, admin.id)[-1]
                assert f"ID {STRANGER.id}" in msg.text
                assert _data(msg.reply_markup) == [
                    f"acc:op:{STRANGER.id}", f"acc:view:{STRANGER.id}", f"acc:rej:{STRANGER.id}",
                ]

    asyncio.run(scenario())


def test_request_still_counts_as_sent_when_only_a_super_admin_gets_it():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            h.session.unreachable.add(OWNER.id)
            await h.private_text(STRANGER, "/admin")
            assert texts.ACCESS_SENT in h.texts_to(STRANGER.id)

    asyncio.run(scenario())


def test_super_admin_grants_operator_and_viewer_first_decision_wins():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            await h.private_text(STRANGER, "/admin")
            await h.owner_click(AccessCb(action="op", uid=STRANGER.id), user=BOSS)
            role = await h.db.get_role(STRANGER.id)
            assert role.role == "operator" and role.granted_by == BOSS.id
            assert ("grant", "operator", BOSS.id) in await h.db.role_events(STRANGER.id)
            assert texts.ACCESS_GRANTED.format(role="Operator") in h.texts_to(STRANGER.id)
            edited = [c for c in h.session.calls if isinstance(c, EditMessageText)][-1]
            assert "«Operator»" in edited.text and "Valiyev" in edited.text
            # The owner's copy of the same request is already decided.
            await h.owner_click(AccessCb(action="view", uid=STRANGER.id))
            assert texts.ACCESS_ALREADY_DECIDED in h.popups()
            assert (await h.db.get_role(STRANGER.id)).role == "operator"

            # Report viewer from the panel, and a rejection.
            await h.private_text(NEWBIE, "/admin")
            await h.owner_click(PanelCb(action="view", uid=NEWBIE.id), user=BOSS)
            assert (await h.db.get_role(NEWBIE.id)).role == "viewer"
            await h.private_text(NOBODY, "/admin")
            await h.owner_click(PanelCb(action="rej", uid=NOBODY.id), user=BOSS)
            assert (await h.db.get_access_request(NOBODY.id)).status == "rejected"
            assert ("reject", None, BOSS.id) in await h.db.role_events(NOBODY.id)

    asyncio.run(scenario())


def test_super_admin_cannot_touch_super_admins_or_the_owner():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            await h.grant(SUPER2, "super")
            await h.grant(OPERATOR, "op")
            # Remove or demote another super admin: refused.
            await h.owner_click(PanelCb(action="del", uid=SUPER2.id), user=BOSS)
            await h.owner_click(PanelCb(action="yes", uid=SUPER2.id), user=BOSS)
            await h.owner_click(PanelCb(action="chg", uid=SUPER2.id), user=BOSS)
            assert (await h.db.get_role(SUPER2.id)).role == "super"
            # Raise an operator to super admin: refused.
            await h.owner_click(PanelCb(action="chg", uid=OPERATOR.id), user=BOSS)
            assert (await h.db.get_role(OPERATOR.id)).role == "operator"
            assert h.popups().count(texts.ACCESS_OWNER_ONLY_ROLE) == 3
            assert texts.PANEL_NOT_FOUND in h.popups()  # "yes" on a super admin removes nothing
            # The owner and oneself are off limits.
            for target in (OWNER, BOSS):
                await h.owner_click(PanelCb(action="yes", uid=target.id), user=BOSS)
            assert h.popups().count(texts.ACCESS_OWNER_SELF) == 2
            assert (await h.db.get_role(BOSS.id)).role == "super"
            assert not any(isinstance(c, BanChatMember) for c in h.session.calls)

    asyncio.run(scenario())


def test_super_admin_removes_operator_and_viewer():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            await h.grant(OPERATOR, "op")
            await h.grant(STRANGER, "view")
            for target in (OPERATOR, STRANGER):
                await h.owner_click(PanelCb(action="del", uid=target.id), user=BOSS)
                await h.owner_click(PanelCb(action="yes", uid=target.id), user=BOSS)
                assert await h.db.get_role(target.id) is None
                events = await h.db.role_events(target.id)
                assert any(e[0] == "remove" and e[2] == BOSS.id for e in events)
                assert texts.ACCESS_REMOVED in h.texts_to(target.id)
            bans = [c.user_id for c in h.session.calls if isinstance(c, BanChatMember)]
            assert bans == [OPERATOR.id]  # the viewer is not in the control group

    asyncio.run(scenario())


def test_role_raised_by_owner_meanwhile_is_not_removed_by_super_admin():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            await h.grant(OPERATOR, "op")
            await h.owner_click(PanelCb(action="del", uid=OPERATOR.id), user=BOSS)
            await h.owner_click(PanelCb(action="chg", uid=OPERATOR.id))  # owner: now super
            await h.owner_click(PanelCb(action="yes", uid=OPERATOR.id), user=BOSS)
            assert (await h.db.get_role(OPERATOR.id)).role == "super"
            assert texts.PANEL_NOT_FOUND in h.popups()

    asyncio.run(scenario())


def test_super_admin_panel_lists_only_operators_and_viewers_with_who_granted():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            await h.grant(SUPER2, "super")
            await h.grant(OPERATOR, "op")
            await h.private_text(STRANGER, "/admin")
            await h.owner_click(AccessCb(action="view", uid=STRANGER.id), user=BOSS)
            await h.private_text(NEWBIE, "/admin")

            for command in ("/adminlar", "/admin"):
                await h.private_text(BOSS, command)
                panel = _sent(h, BOSS.id)[-1]
                assert "Operator Karimov" in panel.text and "Begona" in panel.text
                assert "Bobur" not in panel.text  # another super admin is not shown
                assert "berdi: bot egasi" in panel.text and "berdi: Ali Valiyev" in panel.text
                assert texts.PANEL_HELP_SUPER in panel.text
                data = _data(panel.reply_markup)
                assert not any(d.startswith("pnl:chg") or d.startswith("pnl:super") for d in data)
                assert f"pnl:op:{NEWBIE.id}" in data and f"pnl:view:{NEWBIE.id}" in data

            # The owner sees everyone, with the change and super admin buttons.
            await h.private_text(OWNER, "/adminlar")
            panel = _sent(h, OWNER.id)[-1]
            assert "Bobur" in panel.text and "Ali Valiyev" in panel.text
            data = _data(panel.reply_markup)
            assert f"pnl:chg:{OPERATOR.id}" in data and f"pnl:super:{NEWBIE.id}" in data

    asyncio.run(scenario())


def test_removed_super_admin_loses_the_panel_at_once():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            await h.private_text(STRANGER, "/admin")
            await h.owner_click(PanelCb(action="del", uid=BOSS.id))
            await h.owner_click(PanelCb(action="yes", uid=BOSS.id))
            await h.owner_click(AccessCb(action="op", uid=STRANGER.id), user=BOSS)
            assert await h.db.get_role(STRANGER.id) is None
            assert texts.ACCESS_DENIED_POPUP in h.popups()
            await h.private_text(BOSS, "/adminlar")
            assert h.texts_to(BOSS.id)[-1] == texts.ACCESS_DENIED

    asyncio.run(scenario())


# --- owner and super admin may do every operator and report viewer action ------------
def test_owner_and_super_admin_do_operator_and_viewer_work():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            for user in (OWNER, BOSS):
                a = await h.new_appeal()
                await h.click(
                    StatusCb(appeal_id=a.id, status="in_progress"), chat=GROUP_CHAT, user=user
                )
                assert (await h.db.get_appeal(a.id)).status == "in_progress"
                before = len(h.user_calls())
                await h.operator(a.group_message_id, user=user, text="Murojaatingiz tekshirilmoqda")
                assert len(h.user_calls()) > before
                await h.click(ExtendCb(appeal_id=a.id, step="yes"), chat=GROUP_CHAT, user=user)
                assert (await h.db.get_appeal(a.id)).extended_by == user.id
                await h.group_text(user, "/hisobot")
                assert any("Murojaatlar hisoboti" in t for t in h.texts_to(GROUP))
                await h.group_text(user, f"/masul sam {OPERATOR.id}")
                assert (await h.db.list_responsibles())["sam"].user_id == OPERATOR.id
                await h.click(ReportCb(period="m", prev=0), chat=private(user), user=user)
                assert "Respublika bo'yicha" in h.texts_to(user.id)[-1]
                await h.click(ExcelCb(period="m", prev=0), chat=private(user), user=user)
                assert _documents(h, user.id)
            assert texts.ACCESS_DENIED not in h.texts_to(GROUP)
            assert texts.ACCESS_SUPER_ONLY not in h.texts_to(GROUP)

    asyncio.run(scenario())


# --- regional responsible person: own region only -------------------------------------
def test_responsible_person_gets_own_region_report_and_excel_only():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(OPERATOR, "op")
            await h.grant(BOSS, "super")
            await _appeal(h.db, region=QSH, district="Qarshi shahri")
            await _appeal(h.db, region=QSH, district="Koson tumani")
            await _appeal(h.db, region=SAM, district="Urgut tumani")
            await h.db.set_responsible("qsh", OPERATOR.id, "Operator Karimov", BOSS.id)
            await h.db.set_responsible("sam", BOSS.id, "Ali Valiyev", BOSS.id)

            await h.private_text(OPERATOR, "/hisobot")
            menu = h.texts_to(OPERATOR.id)[-1]
            assert menu.startswith(texts.REPORT_MENU) and "Qashqadaryo viloyati" in menu

            await h.click(ReportCb(period="m", prev=0), chat=private(OPERATOR), user=OPERATOR)
            report = h.texts_to(OPERATOR.id)[-1]
            assert "Oylik hisobot — Qashqadaryo viloyati" in report
            assert "Qashqadaryo viloyati bo'yicha:</b> 2 ta" in report
            assert "Koson tumani" in report and "Qarshi shahri" in report
            assert "Samarqand" not in report and "Urgut" not in report
            assert "Respublika" not in report and "Xorazm" not in report
            assert "Ali Valiyev" not in report  # another region's responsible person

            await h.click(ExcelCb(period="m", prev=0), chat=private(OPERATOR), user=OPERATOR)
            wb = load_workbook(BytesIO(_documents(h, OPERATOR.id)[-1].document.data))
            flat = [str(v) for ws in wb for row in _rows(ws) for v in row if v is not None]
            assert ["Qashqadaryo viloyati bo'yicha jami murojaatlar", 2] in _rows(wb["Umumiy"])
            assert not any("Samarqand" in v or "Urgut" in v or "Xorazm" in v for v in flat)
            assert not any("Respublika" in v for v in flat)

            # A super admin who is also responsible for a region keeps the whole report.
            await h.click(ReportCb(period="m", prev=0), chat=private(BOSS), user=BOSS)
            full = h.texts_to(BOSS.id)[-1]
            assert "Respublika bo'yicha:</b> 3 ta" in full and "Qashqadaryo" in full

            # A date range is limited the same way.
            await h.private_text(OPERATOR, "/hisobot 01.01.2026 31.12.2026")
            assert "Samarqand" not in h.texts_to(OPERATOR.id)[-1]

    asyncio.run(scenario())


def test_responsible_person_loses_region_report_when_removed():
    async def scenario():
        async with AccessHarness() as h:
            await _appeal(h.db, region=QSH)
            await h.db.set_responsible("qsh", NOBODY.id, "Nomalum", OWNER.id)
            await h.click(ReportCb(period="w", prev=0), chat=private(NOBODY), user=NOBODY)
            assert "Qashqadaryo viloyati bo'yicha" in h.texts_to(NOBODY.id)[-1]

            # Another person takes the region: access ends at once, Excel too.
            await h.db.set_responsible("qsh", STRANGER.id, "Begona", OWNER.id)
            count = len(_documents(h, NOBODY.id))
            await h.click(ExcelCb(period="w", prev=0), chat=private(NOBODY), user=NOBODY)
            assert len(_documents(h, NOBODY.id)) == count
            assert texts.REPORT_PRIVATE_DENIED in h.popups()

            await h.db.remove_responsible("qsh")
            await h.private_text(STRANGER, "/hisobot")
            assert h.texts_to(STRANGER.id)[-1] == texts.REPORT_PRIVATE_DENIED

    asyncio.run(scenario())


def test_responsible_person_has_no_group_rights_from_it():
    async def scenario():
        async with AccessHarness() as h:
            a = await h.new_appeal()
            await h.db.set_responsible("qsh", NOBODY.id, "Nomalum", OWNER.id)
            await h.click(StatusCb(appeal_id=a.id, status="resolved"), chat=GROUP_CHAT, user=NOBODY)
            assert (await h.db.get_appeal(a.id)).status == "new"
            await h.group_text(NOBODY, "/hisobot")
            assert texts.ACCESS_DENIED in h.texts_to(GROUP)

    asyncio.run(scenario())
