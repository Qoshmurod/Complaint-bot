"""Access control: owner, super admin and operator roles (Access Control TZ v1.0).

Scenario numbers in the test names follow section 11 of the TZ.
"""
import asyncio
import logging
import sqlite3
from datetime import timedelta

import pytest
from aiogram.methods import (
    AnswerCallbackQuery,
    BanChatMember,
    EditMessageText,
    SendMessage,
    UnbanChatMember,
)
from aiogram.types import Chat, Update, User

from bot import texts
from bot.config import Config, load_config
from bot.db import Database, utcnow
from bot.keyboards import AccessCb, PanelCb, StatusCb
from bot.main import log_access_mode
from bot.services.access import ANONYMOUS_ADMIN_BOT_ID
from tests.test_dialog import OPERATOR, DialogHarness, FilesSession
from tests.test_flow import GROUP, GROUP_CHAT, USER

OWNER = User(id=111000111, is_bot=False, first_name="Qo'shmurod", last_name="Husanov", username="owner_q")
BOSS = User(id=222000222, is_bot=False, first_name="Ali", last_name="Valiyev", username="ali_v")
STRANGER = User(id=333000333, is_bot=False, first_name="Begona")
NOBODY = User(id=444000444, is_bot=False, first_name="Nomalum")
ANON = User(id=ANONYMOUS_ADMIN_BOT_ID, is_bot=True, first_name="Group", username="GroupAnonymousBot")


def private(user: User) -> Chat:
    return Chat(id=user.id, type="private")


class AccessSession(FilesSession):
    """FilesSession that can refuse messages to some chats and refuse bans."""

    def __init__(self):
        super().__init__()
        self.unreachable: set[int] = set()
        self.can_ban = True

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendMessage) and method.chat_id in self.unreachable:
            from aiogram.exceptions import TelegramForbiddenError

            self.calls.append(method)
            raise TelegramForbiddenError(method=method, message="bot was blocked by the user")
        if isinstance(method, BanChatMember) and not self.can_ban:
            from aiogram.exceptions import TelegramBadRequest

            self.calls.append(method)
            raise TelegramBadRequest(method=method, message="not enough rights to restrict")
        return await super().make_request(bot, method, timeout)


class AccessHarness(DialogHarness):
    def __init__(self, owner_id: int | None = OWNER.id):
        super().__init__()
        self.session = AccessSession()
        self.bot = type(self.bot)("42:TEST", session=self.session)
        self.config = Config(bot_token="x", admin_group_id=GROUP, owner_id=owner_id)

    async def private_text(self, user: User, text: str):
        await self.feed(self._message(chat=private(user), user=user, text=text))

    async def group_text(self, user: User, text: str, **kw):
        await self.feed(self._message(chat=GROUP_CHAT, user=user, text=text, **kw))

    async def owner_click(self, data, user: User = OWNER):
        await self.click(data, chat=private(user), user=user)

    async def grant(self, user: User, action: str = "op"):
        await self.private_text(user, "/admin")
        await self.owner_click(AccessCb(action=action, uid=user.id))

    def texts_to(self, chat_id: int) -> list[str]:
        return [
            c.text for c in self.session.calls
            if isinstance(c, (SendMessage, EditMessageText)) and getattr(c, "chat_id", None) == chat_id
        ]

    def popups(self) -> list[str]:
        return [c.text for c in self.session.calls if isinstance(c, AnswerCallbackQuery) and c.text]


# --- scenario 1 ------------------------------------------------------------------------
def test_1_no_role_status_button_is_refused():
    async def scenario():
        async with AccessHarness() as h:
            a = await h.new_appeal()
            await h.click(StatusCb(appeal_id=a.id, status="resolved"), chat=GROUP_CHAT, user=STRANGER)
            assert (await h.db.get_appeal(a.id)).status == "new"
            assert texts.ACCESS_DENIED_POPUP in h.popups()
            assert not any("holati o'zgardi" in t for t in h.texts_to(USER.id))

    asyncio.run(scenario())


# --- scenario 2 ------------------------------------------------------------------------
def test_2_no_role_reply_is_not_sent_to_citizen():
    async def scenario():
        async with AccessHarness() as h:
            a = await h.new_appeal()
            before = len(h.user_calls())
            await h.operator(a.group_message_id, user=STRANGER, text="Sizga javob")
            await h.operator(a.group_message_id, user=STRANGER, text="#note ichki izoh")
            assert len(h.user_calls()) == before  # nothing reached the citizen
            assert await h.db.list_dialog(a.id) == []  # not stored as a message or note
            assert h.texts_to(GROUP).count(texts.ACCESS_DENIED) == 2

    asyncio.run(scenario())


# --- scenario 3 ------------------------------------------------------------------------
def test_3_request_approved_as_operator_who_can_then_work():
    async def scenario():
        async with AccessHarness() as h:
            a = await h.new_appeal()
            await h.private_text(OPERATOR, "/admin")
            assert texts.ACCESS_SENT in h.texts_to(OPERATOR.id)
            request = [c for c in h.session.sent_to(OWNER.id) if isinstance(c, SendMessage)][-1]
            assert f"ID {OPERATOR.id}" in request.text and "Operator Karimov" in request.text
            buttons = [b.text for row in request.reply_markup.inline_keyboard for b in row]
            assert buttons == [
                texts.BTN_GRANT_OPERATOR, texts.BTN_GRANT_SUPER,
                texts.BTN_GRANT_VIEWER, texts.BTN_REJECT,
            ]
            # The role is not in the button: only the action and the person's id.
            assert all(
                b.callback_data in {
                    f"acc:op:{OPERATOR.id}", f"acc:super:{OPERATOR.id}",
                    f"acc:view:{OPERATOR.id}", f"acc:rej:{OPERATOR.id}",
                }
                for row in request.reply_markup.inline_keyboard for b in row
            )

            await h.owner_click(AccessCb(action="op", uid=OPERATOR.id))
            role = await h.db.get_role(OPERATOR.id)
            assert role.role == "operator" and role.granted_by == OWNER.id
            assert await h.db.get_access_request(OPERATOR.id) is None
            assert texts.ACCESS_GRANTED.format(role="Operator") in h.texts_to(OPERATOR.id)
            edited = [c for c in h.session.calls if isinstance(c, EditMessageText)][-1]
            assert "«Operator»" in edited.text and "Husanov" in edited.text
            assert [e[0] for e in await h.db.role_events(OPERATOR.id)] == ["request", "grant"]

            # The operator now works with appeals.
            await h.click(StatusCb(appeal_id=a.id, status="in_progress"), chat=GROUP_CHAT, user=OPERATOR)
            assert (await h.db.get_appeal(a.id)).status == "in_progress"
            await h.operator(a.group_message_id, text="Murojaatingiz tekshirilmoqda")
            assert any("tekshirilmoqda" in (getattr(c, "text", "") or "") for c in h.user_calls())
            # /admin again just shows the role.
            await h.private_text(OPERATOR, "/admin")
            assert texts.ACCESS_HAS_ROLE.format(role="Operator") in h.texts_to(OPERATOR.id)

    asyncio.run(scenario())


# --- scenario 4 ------------------------------------------------------------------------
def test_4_operator_cannot_change_responsibles_super_admin_can():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(OPERATOR, "op")
            await h.grant(BOSS, "super")
            await h.group_text(OPERATOR, f"/masul qsh {OPERATOR.id}")
            assert texts.ACCESS_SUPER_ONLY in h.texts_to(GROUP)
            assert await h.db.list_responsibles() == {}
            await h.group_text(OPERATOR, "/masul_ochir qsh")
            assert h.texts_to(GROUP).count(texts.ACCESS_SUPER_ONLY) == 2
            # The list and the report stay open to operators.
            await h.group_text(OPERATOR, "/masul")
            assert any("Viloyat mas'ullari" in t for t in h.texts_to(GROUP))
            await h.group_text(OPERATOR, "/hisobot")
            assert any("Murojaatlar hisoboti" in t for t in h.texts_to(GROUP))

            await h.group_text(BOSS, f"/masul qsh {OPERATOR.id}")
            assert (await h.db.list_responsibles())["qsh"].user_id == OPERATOR.id
            # A person with no role is refused even the list.
            await h.group_text(STRANGER, "/masul")
            await h.group_text(STRANGER, "/hisobot")
            assert h.texts_to(GROUP).count(texts.ACCESS_DENIED) == 2

    asyncio.run(scenario())


# --- scenario 5 ------------------------------------------------------------------------
def test_5_only_owner_and_super_admins_use_approval_buttons():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            await h.grant(OPERATOR, "op")
            await h.private_text(STRANGER, "/admin")
            # A forwarded approval message pressed by an operator or by a person with no role.
            for presser in (OPERATOR, NOBODY):
                await h.owner_click(AccessCb(action="op", uid=STRANGER.id), user=presser)
                await h.owner_click(PanelCb(action="op", uid=STRANGER.id), user=presser)
            assert await h.db.get_role(STRANGER.id) is None
            assert (await h.db.get_access_request(STRANGER.id)).status == "pending"
            assert h.popups().count(texts.ACCESS_DENIED_POPUP) == 4
            # A super admin cannot give the super admin role.
            await h.owner_click(AccessCb(action="super", uid=STRANGER.id), user=BOSS)
            await h.owner_click(PanelCb(action="super", uid=STRANGER.id), user=BOSS)
            assert await h.db.get_role(STRANGER.id) is None
            assert h.popups().count(texts.ACCESS_OWNER_ONLY_ROLE) == 2
            # Panel actions on others are refused too, and so is the panel itself.
            await h.owner_click(PanelCb(action="yes", uid=BOSS.id), user=OPERATOR)
            assert (await h.db.get_role(BOSS.id)).role == "super"
            await h.private_text(OPERATOR, "/adminlar")
            assert texts.ACCESS_DENIED in h.texts_to(OPERATOR.id)

    asyncio.run(scenario())


# --- scenario 6 ------------------------------------------------------------------------
def test_6_owner_removes_person_from_role_and_group():
    async def scenario():
        async with AccessHarness() as h:
            a = await h.new_appeal()
            await h.grant(OPERATOR, "op")
            await h.private_text(OWNER, "/adminlar")
            panel = h.texts_to(OWNER.id)[-1]
            assert "Operator Karimov" in panel and "Operator" in panel

            await h.owner_click(PanelCb(action="del", uid=OPERATOR.id))
            assert "olib tashlaysizmi" in h.texts_to(OWNER.id)[-1]
            assert await h.db.get_role(OPERATOR.id) is not None  # nothing done before "Ha"
            await h.owner_click(PanelCb(action="back", uid=0))
            assert await h.db.get_role(OPERATOR.id) is not None

            await h.owner_click(PanelCb(action="del", uid=OPERATOR.id))
            await h.owner_click(PanelCb(action="yes", uid=OPERATOR.id))
            assert await h.db.get_role(OPERATOR.id) is None
            bans = [c for c in h.session.calls if isinstance(c, (BanChatMember, UnbanChatMember))]
            assert [(type(c), c.chat_id, c.user_id) for c in bans] == [
                (BanChatMember, GROUP, OPERATOR.id), (UnbanChatMember, GROUP, OPERATOR.id),
            ]
            assert texts.ACCESS_REMOVED in h.texts_to(OPERATOR.id)
            assert [e[0] for e in await h.db.role_events(OPERATOR.id)][-1] == "remove"

            # Access is gone at once, without a restart.
            await h.click(StatusCb(appeal_id=a.id, status="resolved"), chat=GROUP_CHAT, user=OPERATOR)
            assert (await h.db.get_appeal(a.id)).status == "new"
            # A second "Ha" (double press) changes nothing.
            await h.owner_click(PanelCb(action="yes", uid=OPERATOR.id))
            assert texts.PANEL_NOT_FOUND in h.popups()

    asyncio.run(scenario())


def test_6_remove_without_ban_right_tells_owner_to_do_it_by_hand():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(OPERATOR, "op")
            h.session.can_ban = False
            await h.owner_click(PanelCb(action="yes", uid=OPERATOR.id))
            assert await h.db.get_role(OPERATOR.id) is None
            assert "qo'lda chiqaring" in h.texts_to(OWNER.id)[-1]

    asyncio.run(scenario())


# --- scenario 7 ------------------------------------------------------------------------
def test_7_one_waiting_request_and_24h_wait_after_rejection():
    async def scenario():
        async with AccessHarness() as h:
            await h.private_text(STRANGER, "/admin")
            await h.private_text(STRANGER, "/admin")
            assert texts.ACCESS_PENDING in h.texts_to(STRANGER.id)
            requests = [c for c in h.session.sent_to(OWNER.id) if isinstance(c, SendMessage)]
            assert len(requests) == 1  # the owner is asked once

            await h.owner_click(AccessCb(action="rej", uid=STRANGER.id))
            assert texts.ACCESS_REJECTED in h.texts_to(STRANGER.id)
            assert await h.db.get_role(STRANGER.id) is None
            # Pressed again, or another button after the decision: nothing happens.
            await h.owner_click(AccessCb(action="op", uid=STRANGER.id))
            assert await h.db.get_role(STRANGER.id) is None
            assert texts.ACCESS_ALREADY_DECIDED in h.popups()

            await h.private_text(STRANGER, "/admin")
            assert any(t.startswith("⏳ So'rovingiz rad etilgan") for t in h.texts_to(STRANGER.id))
            assert (await h.db.get_access_request(STRANGER.id)).status == "rejected"

            # 24 hours later a new request goes through.
            past = (utcnow() - timedelta(hours=24, seconds=1)).isoformat()
            await h.db.conn.execute(
                "UPDATE access_requests SET decided_at = ? WHERE user_id = ?", (past, STRANGER.id)
            )
            await h.db.conn.commit()
            await h.private_text(STRANGER, "/admin")
            assert (await h.db.get_access_request(STRANGER.id)).status == "pending"
            assert h.texts_to(STRANGER.id)[-1] == texts.ACCESS_SENT
            assert [e[0] for e in await h.db.role_events(STRANGER.id)] == ["request", "reject", "request"]

    asyncio.run(scenario())


# --- scenario 8 ------------------------------------------------------------------------
def test_8_anonymous_group_admin_is_refused():
    async def scenario():
        async with AccessHarness() as h:
            a = await h.new_appeal()
            before = len(h.user_calls())
            await h.operator(a.group_message_id, user=ANON, sender_chat=GROUP_CHAT, text="Javob")
            await h.feed(h._message(chat=GROUP_CHAT, user=ANON, sender_chat=GROUP_CHAT, text="/masul qsh 5"))
            assert h.texts_to(GROUP).count(texts.ACCESS_ANONYMOUS) == 2
            assert len(h.user_calls()) == before
            assert await h.db.list_responsibles() == {}
            await h.click(StatusCb(appeal_id=a.id, status="resolved"), chat=GROUP_CHAT, user=ANON)
            assert (await h.db.get_appeal(a.id)).status == "new"
            assert texts.ACCESS_ANONYMOUS in h.popups()

    asyncio.run(scenario())


# --- scenario 9 ------------------------------------------------------------------------
def test_9_owner_id_empty_keeps_old_behaviour(monkeypatch, caplog):
    monkeypatch.setenv("BOT_TOKEN", "1:x")
    monkeypatch.setenv("ADMIN_GROUP_ID", str(GROUP))
    monkeypatch.setenv("OWNER_ID", "")
    config = load_config()
    assert config.owner_id is None
    with caplog.at_level(logging.INFO, logger="bot.main"):
        log_access_mode(config)
    assert [r.levelname for r in caplog.records] == ["WARNING"]

    async def scenario():
        async with AccessHarness(owner_id=None) as h:
            a = await h.new_appeal()
            await h.click(StatusCb(appeal_id=a.id, status="in_progress"), chat=GROUP_CHAT, user=STRANGER)
            assert (await h.db.get_appeal(a.id)).status == "in_progress"
            await h.operator(a.group_message_id, user=STRANGER, text="Eski usulda javob")
            assert any("Eski usulda javob" in (getattr(c, "text", "") or "") for c in h.user_calls())
            await h.private_text(STRANGER, "/admin")
            assert texts.ACCESS_OFF in h.texts_to(STRANGER.id)
            assert await h.db.get_access_request(STRANGER.id) is None

    asyncio.run(scenario())


@pytest.mark.parametrize("raw", ["abc", "-5", "12.5", "0"])
def test_9_owner_id_not_a_number_stops_start(monkeypatch, raw):
    monkeypatch.setenv("BOT_TOKEN", "1:x")
    monkeypatch.setenv("ADMIN_GROUP_ID", str(GROUP))
    monkeypatch.setenv("OWNER_ID", raw)
    with pytest.raises(RuntimeError, match="OWNER_ID"):
        load_config()


def test_9_owner_id_set_is_logged_without_warning(monkeypatch, caplog):
    monkeypatch.setenv("BOT_TOKEN", "1:x")
    monkeypatch.setenv("ADMIN_GROUP_ID", str(GROUP))
    monkeypatch.setenv("OWNER_ID", " 111000111 ")
    config = load_config()
    assert config.owner_id == OWNER.id
    with caplog.at_level(logging.INFO, logger="bot.main"):
        log_access_mode(config)
    assert [r.levelname for r in caplog.records] == ["INFO"]


# --- scenario 10 -----------------------------------------------------------------------
def test_10_existing_database_keeps_data_and_gets_new_tables(tmp_path):
    path = str(tmp_path / "appeals.db")

    async def make_old():
        db = Database(path)
        await db.connect()
        appeal = await db.create_appeal(
            user_id=5, is_anonymous=True, region="R", district="D", body="Eski murojaat matni",
            full_name=None, phone=None, attachments=[],
        )
        await db.set_status(appeal.id, "accepted")
        await db.close()
        return appeal.id

    appeal_id = asyncio.run(make_old())
    # Turn it into a database of the previous version: no access-control tables.
    old = sqlite3.connect(path)
    old.executescript("DROP TABLE roles; DROP TABLE access_requests; DROP TABLE role_events;")
    old.close()

    async def upgrade():
        db = Database(path)
        await db.connect()
        a = await db.get_appeal(appeal_id)
        assert (a.status, a.body) == ("accepted", "Eski murojaat matni")
        assert await db.list_roles() == []
        assert await db.add_access_request(9, "Xodim", None)
        assert (await db.grant_request(9, "operator", 1)).user_id == 9
        await db.close()
        # A second start changes nothing.
        db = Database(path)
        await db.connect()
        assert (await db.get_role(9)).role == "operator"
        assert (await db.get_appeal(appeal_id)).status == "accepted"
        await db.close()

    asyncio.run(upgrade())


# --- section 10 and other rules -----------------------------------------------------------
def test_change_role_reads_role_from_db_and_notifies():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(OPERATOR, "op")
            await h.owner_click(PanelCb(action="chg", uid=OPERATOR.id))
            assert (await h.db.get_role(OPERATOR.id)).role == "super"
            await h.owner_click(PanelCb(action="chg", uid=OPERATOR.id))
            assert (await h.db.get_role(OPERATOR.id)).role == "operator"
            assert texts.ACCESS_CHANGED.format(role="Super admin") in h.texts_to(OPERATOR.id)
            assert texts.ACCESS_CHANGED.format(role="Operator") in h.texts_to(OPERATOR.id)
            events = await h.db.role_events(OPERATOR.id)
            assert [e[:2] for e in events][-2:] == [("change", "super"), ("change", "operator")]

    asyncio.run(scenario())


def test_owner_cannot_change_or_remove_self_and_gets_panel_on_admin():
    async def scenario():
        async with AccessHarness() as h:
            await h.private_text(OWNER, "/admin")
            assert texts.PANEL_TITLE in h.texts_to(OWNER.id)[-1]
            assert await h.db.get_access_request(OWNER.id) is None
            for action in ("chg", "del", "yes", "op", "rej"):
                await h.owner_click(PanelCb(action=action, uid=OWNER.id))
            assert h.popups().count(texts.ACCESS_OWNER_SELF) == 5
            assert await h.db.role_events(OWNER.id) == []
            # The owner works in the group with no row in `roles`.
            await h.group_text(OWNER, f"/masul qsh {BOSS.id}")
            assert (await h.db.list_responsibles())["qsh"].user_id == BOSS.id

    asyncio.run(scenario())


def test_panel_lists_staff_and_waiting_requests_with_buttons():
    async def scenario():
        async with AccessHarness() as h:
            await h.grant(BOSS, "super")
            await h.private_text(STRANGER, "/admin")
            await h.private_text(OWNER, "/adminlar")
            panel = [c for c in h.session.sent_to(OWNER.id) if isinstance(c, SendMessage)][-1]
            assert "Ali Valiyev" in panel.text and "Super admin" in panel.text
            assert "Kutilayotgan so'rovlar" in panel.text and "Begona" in panel.text
            data = [b.callback_data for row in panel.reply_markup.inline_keyboard for b in row]
            assert data == [
                f"pnl:chg:{BOSS.id}", f"pnl:del:{BOSS.id}",
                f"pnl:op:{STRANGER.id}", f"pnl:super:{STRANGER.id}", f"pnl:view:{STRANGER.id}",
                f"pnl:rej:{STRANGER.id}",
            ]
            # Approving from the panel redraws it.
            await h.owner_click(PanelCb(action="op", uid=STRANGER.id))
            assert (await h.db.get_role(STRANGER.id)).role == "operator"
            assert "Kutilayotgan" not in h.texts_to(OWNER.id)[-1]

    asyncio.run(scenario())


def test_owner_unreachable_keeps_request_and_says_try_later():
    async def scenario():
        async with AccessHarness() as h:
            h.session.unreachable.add(OWNER.id)
            await h.private_text(STRANGER, "/admin")
            assert texts.ACCESS_OWNER_UNREACHABLE in h.texts_to(STRANGER.id)
            assert (await h.db.get_access_request(STRANGER.id)).status == "pending"

    asyncio.run(scenario())


def test_private_id_shows_own_id_group_id_shows_group():
    async def scenario():
        async with AccessHarness() as h:
            await h.private_text(STRANGER, "/id")
            assert texts.MY_ID.format(id=STRANGER.id) in h.texts_to(STRANGER.id)
            await h.group_text(STRANGER, "/id")
            assert f"Chat ID: <code>{GROUP}</code>" in h.texts_to(GROUP)

    asyncio.run(scenario())


def test_telegram_group_admin_status_gives_no_rights():
    async def scenario():
        async with AccessHarness() as h:
            # FakeSession answers getChatMember with True (no member info), so add a
            # session that says STRANGER is a group administrator.
            from aiogram.enums import ChatMemberStatus
            from aiogram.methods import GetChatMember
            from aiogram.types import ChatMemberAdministrator

            original = h.session.make_request

            async def make_request(bot, method, timeout=None):
                if isinstance(method, GetChatMember):
                    return ChatMemberAdministrator.model_construct(
                        status=ChatMemberStatus.ADMINISTRATOR, user=STRANGER
                    )
                return await original(bot, method, timeout)

            h.session.make_request = make_request
            await h.group_text(STRANGER, f"/masul qsh {STRANGER.id}")
            await h.group_text(STRANGER, "/masul_ochir qsh")
            assert await h.db.list_responsibles() == {}
            assert h.texts_to(GROUP).count(texts.ACCESS_DENIED) == 2

    asyncio.run(scenario())
