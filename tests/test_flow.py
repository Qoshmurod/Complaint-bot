"""End-to-end flow test: real dispatcher + handlers, fake Telegram API session."""
import asyncio
from datetime import datetime, timezone
from itertools import count

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, SendMediaGroup, TelegramMethod
from aiogram.types import CallbackQuery, Chat, Message, PhotoSize, Update, User

from bot import texts
from bot.config import Config
from bot.db import Database
from bot.keyboards import ConfirmCb, ConsentCb, DistrictCb, RegionCb, StatusCb, TypeCb
from bot.main import build_dispatcher

GROUP = -100500
# A long, distinctive id: "42" could match a clock time like 11:42 in the header.
USER = User(id=987654321, is_bot=False, first_name="Secret", last_name="Person", username="secret_user")
ADMIN = User(id=7, is_bot=False, first_name="Admin")
PRIVATE = Chat(id=USER.id, type="private")
GROUP_CHAT = Chat(id=GROUP, type="supergroup", title="Control")


class FakeSession(BaseSession):
    """Records every API call and returns plausible results."""

    def __init__(self):
        super().__init__()
        self.calls: list[TelegramMethod] = []
        self._ids = count(1000)

    def _msg(self, chat_id) -> Message:
        return Message(
            message_id=next(self._ids),
            date=datetime.now(timezone.utc),
            chat=Chat(id=chat_id, type="supergroup" if chat_id == GROUP else "private"),
        )

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, AnswerCallbackQuery):
            return True
        if isinstance(method, SendMediaGroup):
            return [self._msg(method.chat_id) for _ in method.media]
        chat_id = getattr(method, "chat_id", None)
        if chat_id is not None and "Message" in str(method.__returning__):
            return self._msg(chat_id)
        return True

    async def close(self):
        pass

    async def stream_content(self, *a, **kw):  # pragma: no cover
        yield b""

    def sent_to(self, chat_id):
        return [c for c in self.calls if getattr(c, "chat_id", None) == chat_id]


class Harness:
    def __init__(self):
        self.session = FakeSession()
        self.bot = Bot("42:TEST", session=self.session)
        self.config = Config(bot_token="x", admin_group_id=GROUP)
        self.db = Database(":memory:")
        self.ids = count(1)
        self.storage = None  # FSM storage; None = the default (MemoryStorage)

    async def __aenter__(self):
        await self.db.connect()
        self.dp = build_dispatcher(self.config, self.db, self.storage)
        return self

    async def __aexit__(self, *exc):
        await self.db.close()

    def _message(self, chat=PRIVATE, user=USER, **kw) -> Message:
        return Message(
            message_id=next(self.ids), date=datetime.now(timezone.utc), chat=chat, from_user=user, **kw
        )

    async def text(self, text):
        await self.dp.feed_update(self.bot, Update(update_id=next(self.ids), message=self._message(text=text)))

    async def photo(self, file_id, album=None):
        msg = self._message(
            photo=[PhotoSize(file_id=file_id, file_unique_id=file_id, width=10, height=10)],
            media_group_id=album,
        )
        await self.dp.feed_update(self.bot, Update(update_id=next(self.ids), message=msg))

    async def click(self, data, chat=PRIVATE, user=USER):
        cq = CallbackQuery(
            id=str(next(self.ids)), from_user=user, chat_instance="ci",
            data=data.pack(), message=self._message(chat=chat, user=user, text="msg"),
        )
        await self.dp.feed_update(self.bot, Update(update_id=next(self.ids), callback_query=cq))


def test_anonymous_flow_end_to_end():
    async def scenario():
        async with Harness() as h:
            await h.text("/start")
            await h.click(ConsentCb(agree="1"))
            await h.text(texts.BTN_NEW)
            await h.click(RegionCb(code="sam"))
            await h.click(DistrictCb(code="sam", idx=0))
            await h.click(TypeCb(kind="anon"))
            await h.text("short")  # rejected: too short
            await h.text("Mahalla raisi <b>pora</b> talab qilmoqda, 2026-yil dekabr.")
            # Album of 3 photos processed concurrently, as Telegram delivers it.
            await asyncio.gather(*(h.photo(f"p{i}", album="A1") for i in range(3)))
            await h.text(texts.BTN_DONE)
            await h.click(ConfirmCb(action="send"))
            await h.click(ConfirmCb(action="send"))  # double click -> ignored

            appeals = await h.db.list_user_appeals(USER.id)
            assert len(appeals) == 1
            a = appeals[0]
            assert a.is_anonymous and a.region == "Samarqand viloyati"
            assert a.district == "Samarqand shahri" and a.group_message_id is not None
            assert len(await h.db.get_attachments(a.id)) == 3

            group_calls = h.session.sent_to(GROUP)
            dumped = " ".join(repr(c) for c in group_calls)
            # No identity leaks into the control group.
            for secret in ("Secret", "Person", "secret_user", str(USER.id)):
                assert secret not in dumped
            assert "&lt;b&gt;pora&lt;/b&gt;" in dumped
            assert any(isinstance(c, SendMediaGroup) and len(c.media) == 3 for c in group_calls)

            user_texts = [getattr(c, "text", "") or "" for c in h.session.sent_to(USER.id)]
            assert any("№000001" in t for t in user_texts)
            assert any("Matn juda qisqa" in t for t in user_texts)

            # Admin changes status from the group -> user is notified.
            await h.click(StatusCb(appeal_id=a.id, status="in_progress"), chat=GROUP_CHAT, user=ADMIN)
            assert (await h.db.get_appeal(a.id)).status == "in_progress"
            assert any("holati o'zgardi" in (getattr(c, "text", "") or "") for c in h.session.sent_to(USER.id))

            # Same button pressed from a private chat is refused.
            await h.click(StatusCb(appeal_id=a.id, status="resolved"))
            assert (await h.db.get_appeal(a.id)).status == "in_progress"

    asyncio.run(scenario())


def test_open_flow_requires_own_contact_and_consent():
    async def scenario():
        async with Harness() as h:
            await h.text(texts.BTN_NEW)  # no consent yet
            assert await h.db.list_user_appeals(USER.id) == []
            await h.click(ConsentCb(agree="1"))
            await h.text(texts.BTN_NEW)
            await h.click(RegionCb(code="tsh"))
            await h.click(DistrictCb(code="tsh", idx=1))
            await h.click(TypeCb(kind="open"))
            await h.text("Aliyev Vali")
            await h.text("90 123 45 67")
            await h.text("Ko'chada chiroqlar uch oydan beri yonmayapti.")
            await h.text(texts.BTN_DONE)
            await h.click(ConfirmCb(action="send"))

            (a,) = await h.db.list_user_appeals(USER.id)
            assert not a.is_anonymous
            assert (a.full_name, a.phone) == ("Aliyev Vali", "+998901234567")
            dumped = " ".join(repr(c) for c in h.session.sent_to(GROUP))
            assert "Aliyev Vali" in dumped and "+998901234567" in dumped

    asyncio.run(scenario())
