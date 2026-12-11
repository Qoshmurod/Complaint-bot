"""Two-way messaging: operator replies in the group <-> citizen replies in private chat."""
import asyncio
from datetime import datetime, timezone

from aiogram.methods import (
    EditMessageText,
    GetFile,
    SendDocument,
    SendMediaGroup,
    SendMessage,
    SendPhoto,
    SendVideoNote,
    SetMessageReaction,
)
from aiogram.types import (
    BufferedInputFile,
    Chat,
    Document,
    File,
    Message,
    PhotoSize,
    Update,
    User,
    VideoNote,
)

from bot import texts
from bot.config import Config
from bot.db import Attachment
from bot.handlers import dialog
from bot.keyboards import ConsentCb, DialogPickCb
from bot.db import Database
from bot.services.delivery import deliver
from tests.test_flow import GROUP, GROUP_CHAT, PRIVATE, USER, FakeSession, Harness

BOT_USER = User(id=555000111, is_bot=True, first_name="MurojaatBot")
OTHER_GROUP = Chat(id=-100999, type="supergroup", title="Other")
# Values that must never cross from one side to the other.
CITIZEN_SECRETS = ("Secret", "Person", "secret_user", str(USER.id), "Aliyev Vali", "+998901234567")
OPERATOR = User(id=777000123, is_bot=False, first_name="Operator", last_name="Karimov")
OPERATOR_SECRETS = ("Operator", "Karimov", str(OPERATOR.id), "operator_name.pdf")


class FilesSession(FakeSession):
    """FakeSession that also serves getFile and file downloads."""

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetFile):
            self.calls.append(method)
            return File(
                file_id=method.file_id, file_unique_id=method.file_id,
                file_size=10, file_path="documents/file_7.pdf",
            )
        return await super().make_request(bot, method, timeout)

    async def stream_content(self, *a, **kw):
        yield b"%PDF-1.4 test"


class DialogHarness(Harness):
    def __init__(self, dialog_limit: int = 20):
        super().__init__()
        self.session = FilesSession()
        self.bot = type(self.bot)("42:TEST", session=self.session)
        self.config = Config(bot_token="x", admin_group_id=GROUP, dialog_daily_limit=dialog_limit)

    async def __aenter__(self):
        await super().__aenter__()
        dialog._locks.clear()
        dialog._last_album.clear()
        return self

    async def new_appeal(self, anonymous: bool = True):
        appeal = await self.db.create_appeal(
            user_id=USER.id, is_anonymous=anonymous, region="R", district="D",
            body="Pora talab qilinmoqda, batafsil matn.",
            full_name=None if anonymous else "Aliyev Vali",
            phone=None if anonymous else "+998901234567",
            attachments=[Attachment("photo", "p1")],
        )
        await deliver(self.bot, self.config, self.db, appeal)
        return await self.db.get_appeal(appeal.id)

    async def feed(self, msg: Message):
        await self.dp.feed_update(self.bot, Update(update_id=next(self.ids), message=msg))

    def _ref(self, message_id: int, chat: Chat, user: User) -> Message:
        return Message(
            message_id=message_id, date=datetime.now(timezone.utc), chat=chat, from_user=user, text="…"
        )

    async def operator(self, reply_to: int, chat=GROUP_CHAT, user=OPERATOR, **kw):
        await self.feed(
            self._message(chat=chat, user=user, reply_to_message=self._ref(reply_to, chat, BOT_USER), **kw)
        )

    async def citizen(self, reply_to: int, **kw):
        await self.feed(self._message(reply_to_message=self._ref(reply_to, PRIVATE, BOT_USER), **kw))

    async def last_to_user_id(self, appeal_id: int) -> int:
        rows = [m for m in await self.db.list_dialog(appeal_id) if m.direction == "to_user"]
        return rows[-1].user_message_id

    def user_calls(self):
        return self.session.sent_to(USER.id)

    def group_calls(self):
        return self.session.sent_to(GROUP)


def _dump(calls) -> str:
    return " ".join(repr(c) for c in calls)


def test_operator_reply_reaches_citizen_without_operator_name():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            await h.operator(a.group_message_id, text="Aniq manzilni yozib bera olasizmi?")

            sent = [c for c in h.user_calls() if isinstance(c, SendMessage)]
            assert len(sent) == 1
            assert "№000001 bo'yicha javob" in sent[0].text
            assert "Aniq manzilni yozib bera olasizmi?" in sent[0].text
            dumped = _dump(h.user_calls())
            for secret in OPERATOR_SECRETS:
                assert secret not in dumped
            # Operators get a quiet 👍 reaction, not a new message.
            assert any(isinstance(c, SetMessageReaction) for c in h.group_calls())

            (row,) = await h.db.list_dialog(a.id)
            assert (row.direction, row.kind, row.text) == (
                "to_user", "text", "Aniq manzilni yozib bera olasizmi?",
            )

    asyncio.run(scenario())


def test_citizen_reply_goes_under_appeal_header_without_identity():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            await h.operator(a.group_message_id, text="Sana qachon edi?")
            bot_msg = await h.last_to_user_id(a.id)
            before = len(h.group_calls())

            await h.citizen(bot_msg, text="10-dekabr, soat 15:00 <b>atrofida</b>")

            new = h.group_calls()[before:]
            (post,) = [c for c in new if isinstance(c, SendMessage)]
            assert post.reply_parameters.message_id == a.group_message_id
            assert "№000001 — fuqarodan xabar" in post.text
            assert "&lt;b&gt;atrofida&lt;/b&gt;" in post.text  # user input is escaped
            dumped = _dump(new)
            for secret in CITIZEN_SECRETS:
                assert secret not in dumped
            user_texts = [getattr(c, "text", "") or "" for c in h.user_calls()]
            assert any("Xabaringiz №000001" in t for t in user_texts)

            rows = await h.db.list_dialog(a.id)
            assert [r.direction for r in rows] == ["to_user", "from_user"]
            assert rows[1].group_message_id == _lookup(h, post)

    asyncio.run(scenario())


def _lookup(h, call) -> int:
    """Message id the fake session returned for `call` (ids are handed out in call order)."""
    ids = iter(range(1000, 10_000))
    for c in h.session.calls:
        if isinstance(c, SendMediaGroup):
            for _ in c.media:
                next(ids)
            continue
        if getattr(c, "chat_id", None) is not None and "Message" in str(c.__returning__):
            mid = next(ids)
            if c is call:
                return mid
    raise AssertionError("call not found")


def test_operator_can_reply_to_citizen_message_and_it_routes_back():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            other = await h.new_appeal()  # a second appeal must not catch the reply
            await h.operator(a.group_message_id, text="Savol 1")
            await h.citizen(await h.last_to_user_id(a.id), text="Javob 1")
            citizen_post = [r for r in await h.db.list_dialog(a.id) if r.direction == "from_user"][0]

            # Operator replies to the bot's copy of the citizen's message in the group.
            await h.operator(citizen_post.group_message_id, text="Rahmat, yana bir savol")
            rows = await h.db.list_dialog(a.id)
            assert [r.direction for r in rows] == ["to_user", "from_user", "to_user"]
            assert await h.db.list_dialog(other.id) == []

            # And the citizen can reply to their own earlier message too.
            await h.citizen(citizen_post.user_message_id, text="Qo'shimcha ma'lumot")
            assert [r.direction for r in await h.db.list_dialog(a.id)][-1] == "from_user"

    asyncio.run(scenario())


def test_closed_appeal_refuses_citizen_messages():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            await h.operator(a.group_message_id, text="Ko'rib chiqildi.")
            bot_msg = await h.last_to_user_id(a.id)
            for status in ("resolved", "rejected"):
                await h.db.set_status(a.id, status)
                before = len(h.group_calls())
                await h.citizen(bot_msg, text="Yana yozmoqchiman")
                assert len(h.group_calls()) == before
                last = h.user_calls()[-1]
                assert "yopilgan" in last.text and texts.STATUSES[status] in last.text
            assert [r.direction for r in await h.db.list_dialog(a.id)] == ["to_user"]

            # Operators may still write after closing (e.g. a final explanation).
            await h.operator(a.group_message_id, text="Yakuniy javob")
            assert len(await h.db.list_dialog(a.id)) == 2

    asyncio.run(scenario())


def test_daily_message_limit():
    async def scenario():
        async with DialogHarness(dialog_limit=2) as h:
            a = await h.new_appeal()
            await h.operator(a.group_message_id, text="Savol")
            bot_msg = await h.last_to_user_id(a.id)
            for i in range(3):
                await h.citizen(bot_msg, text=f"Xabar {i}")
            rows = [r for r in await h.db.list_dialog(a.id) if r.direction == "from_user"]
            assert [r.text for r in rows] == ["Xabar 0", "Xabar 1"]
            assert "2 tadan ortiq xabar" in h.user_calls()[-1].text

    asyncio.run(scenario())


def test_only_control_group_replies_count():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            # A command, a reply in another group, a reply to an unknown message, and a
            # message from another bot: none reaches the citizen.
            await h.operator(a.group_message_id, text="/id")
            await h.operator(a.group_message_id, chat=OTHER_GROUP, text="Begona guruh")
            await h.operator(999_999, text="Boshqa xabarga javob")
            await h.operator(a.group_message_id, user=BOT_USER, text="Bot xabari")
            assert [c for c in h.user_calls() if isinstance(c, SendMessage)] == []
            assert await h.db.list_dialog(a.id) == []

            # A citizen reply to a message that is not part of any conversation is not
            # routed by itself: the bot asks which appeal it is about.
            await h.citizen(a.group_message_id, text="Tasodifiy reply")
            assert await h.db.list_dialog(a.id) == []
            assert h.user_calls()[-1].text == texts.DIALOG_PICK

    asyncio.run(scenario())


def test_files_are_renamed_both_ways_and_never_forwarded():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal(anonymous=True)
            await h.operator(
                a.group_message_id,
                document=Document(file_id="opdoc", file_unique_id="u1", file_name="operator_name.pdf", file_size=10),
                caption="Xat nusxasi",
            )
            (to_user,) = [c for c in h.user_calls() if isinstance(c, SendDocument)]
            assert isinstance(to_user.document, BufferedInputFile)
            assert to_user.document.filename == "javob_000001.pdf"
            assert "Xat nusxasi" in to_user.caption and "№000001 bo'yicha javob" in to_user.caption

            bot_msg = await h.last_to_user_id(a.id)
            await h.citizen(
                bot_msg,
                document=Document(file_id="userdoc", file_unique_id="u2", file_name="Aliyev Vali.pdf", file_size=10),
            )
            await h.citizen(bot_msg, photo=[PhotoSize(file_id="uphoto", file_unique_id="u3", width=1, height=1)],
                            caption="Rasm")
            group_docs = [c for c in h.group_calls() if isinstance(c, SendDocument)]
            assert group_docs[-1].document.filename == "murojaat_000001_xabar.pdf"
            (photo,) = [c for c in h.group_calls() if isinstance(c, SendPhoto) and c.photo == "uphoto"]
            assert photo.reply_parameters.message_id == a.group_message_id
            dumped = _dump(h.group_calls())
            for secret in CITIZEN_SECRETS:
                assert secret not in dumped
            assert not any("Forward" in type(c).__name__ or "Copy" in type(c).__name__
                           for c in h.session.calls)
            kinds = [r.kind for r in await h.db.list_dialog(a.id)]
            assert kinds == ["document", "document", "photo"]

    asyncio.run(scenario())


def test_video_note_gets_a_label_and_both_messages_route_back():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            await h.operator(
                a.group_message_id,
                video_note=VideoNote(file_id="vn1", file_unique_id="v", length=1, duration=1),
            )
            label, note = h.user_calls()[-2:]
            assert isinstance(label, SendMessage) and "№000001 bo'yicha javob" in label.text
            assert isinstance(note, SendVideoNote)
            label_id = _lookup(h, label)
            await h.citizen(label_id, text="Videoni ko'rdim")
            assert [r.direction for r in await h.db.list_dialog(a.id)] == ["to_user", "from_user"]

    asyncio.run(scenario())


def test_reply_mid_form_goes_to_operators_not_the_form():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            await h.operator(a.group_message_id, text="Savol")
            bot_msg = await h.last_to_user_id(a.id)
            # The citizen is half-way through a new appeal form (waiting for a region).
            await h.click(ConsentCb(agree="1"))
            await h.text(texts.BTN_NEW)
            await h.citizen(bot_msg, text="Javobim")
            assert [r.direction for r in await h.db.list_dialog(a.id)][-1] == "from_user"
            assert "Iltimos, yuqoridagi tugmalardan" not in h.user_calls()[-1].text

    asyncio.run(scenario())


def test_too_long_operator_reply_is_refused():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            await h.operator(a.group_message_id, text="x" * 4000)
            assert [c for c in h.user_calls() if isinstance(c, SendMessage)] == []
            assert "juda uzun" in h.group_calls()[-1].text

    asyncio.run(scenario())


def test_note_is_stored_never_sent_and_routes_replies():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            await h.operator(a.group_message_id, text="#note manzilni tekshirish kerak")
            await h.operator(a.group_message_id, text="#NOTE katta harf bilan ham")
            assert [c for c in h.user_calls() if isinstance(c, SendMessage)] == []
            notes = await h.db.list_dialog(a.id)
            assert [n.direction for n in notes] == ["note", "note"]
            assert notes[0].staff_id == OPERATOR.id and notes[0].user_message_id is None
            reactions = [c for c in h.group_calls() if isinstance(c, SetMessageReaction)]
            assert [r.reaction[0].emoji for r in reactions] == ["✍", "✍"]

            # A colleague replying to the note still talks to the right appeal.
            await h.operator(notes[0].group_message_id, text="Tekshirdim, savol beraman")
            rows = await h.db.list_dialog(a.id)
            assert rows[-1].direction == "to_user"
            # The citizen never sees the note, the operator's id or name.
            dumped = _dump(h.user_calls())
            assert "manzilni tekshirish" not in dumped and "katta harf" not in dumped
            for secret in OPERATOR_SECRETS:
                assert secret not in dumped

    asyncio.run(scenario())


def test_citizen_answer_moves_info_needed_back_to_in_progress():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            await h.db.set_status(a.id, "info_needed")
            await h.operator(a.group_message_id, text="Qaysi kuni bo'lgan?")
            await h.citizen(await h.last_to_user_id(a.id), text="Seshanba kuni")

            assert (await h.db.get_appeal(a.id)).status == "in_progress"
            (edit,) = [c for c in h.group_calls() if isinstance(c, EditMessageText)]
            assert edit.message_id == a.group_message_id
            assert texts.STATUSES["in_progress"] in edit.text
            assert texts.STATUS_BY_CITIZEN in edit.text
            for secret in CITIZEN_SECRETS:
                assert secret not in edit.text

            # Other open statuses are left alone.
            await h.db.set_status(a.id, "accepted")
            await h.citizen(await h.last_to_user_id(a.id), text="Yana bir narsa")
            assert (await h.db.get_appeal(a.id)).status == "accepted"

    asyncio.run(scenario())


def test_message_without_reply_and_no_open_appeal_offers_a_new_one():
    async def scenario():
        async with DialogHarness() as h:
            a = await h.new_appeal()
            await h.db.set_status(a.id, "resolved")
            await h.click(ConsentCb(agree="1"))
            await h.text("Salom, yana bir muammo bor")

            last = h.user_calls()[-1]
            assert last.text == texts.DIALOG_NO_OPEN
            buttons = [b.callback_data for row in last.reply_markup.inline_keyboard for b in row]
            assert buttons == [DialogPickCb(appeal_id=0).pack()]
            assert await h.db.list_dialog(a.id) == []

            await h.click(DialogPickCb(appeal_id=0))
            assert any(getattr(c, "text", None) == texts.ASK_REGION for c in h.user_calls())

    asyncio.run(scenario())


def test_message_without_reply_asks_which_open_appeal():
    async def scenario():
        async with DialogHarness() as h:
            first = await h.new_appeal()
            second = await h.new_appeal()
            await h.text("Qo'shimcha: guvoh bor")
            await h.photo("pic1")  # same batch: no second question
            pickers = [c for c in h.user_calls() if getattr(c, "text", None) == texts.DIALOG_PICK]
            assert len(pickers) == 1
            buttons = [b.callback_data for row in pickers[0].reply_markup.inline_keyboard for b in row]
            assert buttons == [
                DialogPickCb(appeal_id=second.id).pack(),
                DialogPickCb(appeal_id=first.id).pack(),
                DialogPickCb(appeal_id=0).pack(),
            ]

            before = len(h.group_calls())
            await h.click(DialogPickCb(appeal_id=first.id))
            posted = h.group_calls()[before:]
            assert len(posted) == 2
            assert all(c.reply_parameters.message_id == first.group_message_id for c in posted)
            rows = await h.db.list_dialog(first.id)
            assert [r.kind for r in rows] == ["text", "photo"]
            assert await h.db.list_dialog(second.id) == []
            assert "2 ta xabar" in h.user_calls()[-1].text

            # Pressing the old button again finds nothing to send.
            before = len(h.group_calls())
            await h.click(DialogPickCb(appeal_id=first.id))
            assert len(h.group_calls()) == before

    asyncio.run(scenario())


def test_pick_cannot_target_another_users_appeal():
    async def scenario():
        async with DialogHarness() as h:
            mine = await h.new_appeal()
            stranger = await h.db.create_appeal(
                user_id=111222333, is_anonymous=True, region="R", district="D",
                body="Boshqa odamning murojaati matni", full_name=None, phone=None, attachments=[],
            )
            await h.text("Bu xabar menga tegishli")
            await h.click(DialogPickCb(appeal_id=stranger.id))
            assert await h.db.list_dialog(stranger.id) == []
            assert await h.db.list_dialog(mine.id) == []

    asyncio.run(scenario())


def test_limit_is_per_appeal_and_says_when_to_retry():
    async def scenario():
        async with DialogHarness(dialog_limit=1) as h:
            a = await h.new_appeal()
            b = await h.new_appeal()
            for ap in (a, b):
                await h.operator(ap.group_message_id, text="Savol")
            await h.citizen(await h.last_to_user_id(a.id), text="Javob A1")
            await h.citizen(await h.last_to_user_id(a.id), text="Javob A2")
            assert "dan keyin yana yozishingiz mumkin" in h.user_calls()[-1].text
            await h.citizen(await h.last_to_user_id(b.id), text="Javob B1")
            assert [r.text for r in await h.db.list_dialog(a.id) if r.direction == "from_user"] == ["Javob A1"]
            assert [r.text for r in await h.db.list_dialog(b.id) if r.direction == "from_user"] == ["Javob B1"]

    asyncio.run(scenario())


def test_old_database_is_migrated_for_info_needed(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(
        """
        CREATE TABLE users (user_id INTEGER PRIMARY KEY, consented_at TEXT NOT NULL);
        CREATE TABLE appeals (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            is_anonymous INTEGER NOT NULL CHECK (is_anonymous IN (0, 1)),
            region TEXT NOT NULL, district TEXT NOT NULL, full_name TEXT, phone TEXT,
            body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'new'
                CHECK (status IN ('new','accepted','in_progress','resolved','rejected')),
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, group_message_id INTEGER,
            CHECK (is_anonymous = 0 OR (full_name IS NULL AND phone IS NULL))
        );
        CREATE TABLE attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            appeal_id INTEGER NOT NULL REFERENCES appeals (id) ON DELETE CASCADE,
            kind TEXT NOT NULL, file_id TEXT NOT NULL, caption TEXT
        );
        INSERT INTO appeals VALUES (7, 5, 1, 'R', 'D', NULL, NULL, 'Eski murojaat matni',
            'accepted', '2026-12-01T10:00:00+00:00', '2026-12-01T10:00:00+00:00', 900);
        INSERT INTO attachments (appeal_id, kind, file_id) VALUES (7, 'photo', 'old');
        """
    )
    old.commit()
    old.close()

    async def scenario():
        db = Database(str(path))
        await db.connect()
        a = await db.get_appeal(7)
        assert (a.status, a.group_message_id, a.body) == ("accepted", 900, "Eski murojaat matni")
        assert len(await db.get_attachments(7)) == 1
        assert (await db.set_status(7, "info_needed")).status == "info_needed"
        new = await db.create_appeal(
            user_id=5, is_anonymous=True, region="R", district="D", body="Yangi murojaat matni",
            full_name=None, phone=None, attachments=[],
        )
        assert new.id == 8  # AUTOINCREMENT counter survives the rebuild
        await db.close()
        # Connecting again is a no-op.
        db = Database(str(path))
        await db.connect()
        assert (await db.get_appeal(7)).status == "info_needed"
        await db.close()

    asyncio.run(scenario())
