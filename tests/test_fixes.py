"""Regression tests for the bugs fixed after code review."""
import asyncio
from html import unescape

from aiogram.methods import GetFile, SendDocument, SendMessage
from aiogram.types import BufferedInputFile, Document, File, Update

from bot import main as bot_main
from bot import texts
from bot.config import Config
from bot.db import Attachment, Database
from bot.keyboards import ConfirmCb, ConsentCb, DistrictCb, RegionCb, TypeCb
from bot.services.delivery import CAPTION_LIMIT, _caption, deliver
from tests.test_flow import GROUP, USER, FakeSession, Harness


class FilesSession(FakeSession):
    """FakeSession that also serves getFile/downloads and can fail chosen sends."""

    def __init__(self, fail_file_ids=()):
        super().__init__()
        self.fail_file_ids = set(fail_file_ids)

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetFile):
            self.calls.append(method)
            return File(
                file_id=method.file_id, file_unique_id=method.file_id,
                file_size=10, file_path="documents/file_7.pdf",
            )
        if getattr(method, "photo", None) in self.fail_file_ids:
            self.calls.append(method)
            raise RuntimeError("telegram said no")
        return await super().make_request(bot, method, timeout)

    async def stream_content(self, *a, **kw):
        yield b"%PDF-1.4 test"


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


# 1. Caption is cut before escaping, so no HTML entity is ever split.
def test_caption_never_splits_html_entity():
    cap = _caption(Attachment("photo", "f", "x" * 1013 + "&&&<<"), "000001")
    raw = unescape(cap)
    assert utf16_len(raw) <= CAPTION_LIMIT
    assert cap.endswith("&amp;") or cap.endswith("&lt;") or cap.endswith("x")
    assert "&am" not in cap.replace("&amp;", "")
    # Emoji count as 2 UTF-16 units, the way Telegram counts length.
    assert utf16_len(unescape(_caption(Attachment("photo", "f", "😀" * 1000), "1"))) <= CAPTION_LIMIT


# 2. One failed attachment does not stop the rest, and the group is told how many failed.
def test_failed_attachment_does_not_stop_others():
    async def scenario():
        session = FilesSession(fail_file_ids={"bad"})
        h = Harness()
        h.session = session
        h.bot = type(h.bot)("42:TEST", session=session)
        await h.db.connect()
        appeal = await h.db.create_appeal(
            user_id=1, is_anonymous=False, region="R", district="D", body="b" * 30,
            full_name="Ali Vali", phone=None,
            attachments=[Attachment("photo", "bad"), Attachment("voice", "v1"), Attachment("audio", "a1")],
        )
        await deliver(h.bot, h.config, h.db, appeal)
        sent = session.sent_to(GROUP)
        assert any(getattr(c, "voice", None) == "v1" for c in sent)
        assert any(getattr(c, "audio", None) == "a1" for c in sent)
        warnings = [c for c in sent if isinstance(c, SendMessage) and "⚠️" in c.text]
        assert len(warnings) == 1 and "1 ta" in warnings[0].text
        await h.db.close()

    asyncio.run(scenario())


# 3. The retry loop survives an exception and keeps running.
def test_retry_loop_survives_errors(monkeypatch):
    calls = 0

    async def flaky(*_):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("database is locked")

    async def noop(*_):
        return 0

    monkeypatch.setattr(bot_main, "deliver_pending", flaky)
    monkeypatch.setattr(bot_main, "store_pending", noop)
    monkeypatch.setattr(bot_main, "RETRY_INTERVAL_SEC", 0)

    async def scenario():
        task = asyncio.create_task(bot_main.retry_loop(None, None, None, None))
        while calls < 3 and not task.done():
            await asyncio.sleep(0)
        assert not task.done()
        task.cancel()

    asyncio.run(scenario())
    assert calls >= 3


# 4. A failed appeal insert is fully rolled back even when another write commits meanwhile.
def test_failed_insert_not_half_committed_by_concurrent_write():
    async def scenario():
        db = Database(":memory:")
        await db.connect()
        bad = [Attachment("not-a-kind", "x")]  # violates the CHECK constraint
        results = await asyncio.gather(
            db.create_appeal(
                user_id=1, is_anonymous=True, region="R", district="D", body="b" * 30,
                full_name=None, phone=None, attachments=bad,
            ),
            db.set_consent(2),
            return_exceptions=True,
        )
        assert isinstance(results[0], Exception)
        assert await db.list_user_appeals(1) == []
        assert await db.has_consent(2)
        await db.close()

    asyncio.run(scenario())


async def _to_attachments(h: Harness, kind="anon"):
    await h.text("/start")
    await h.click(ConsentCb(agree="1"))
    await h.text(texts.BTN_NEW)
    await h.click(RegionCb(code="sam"))
    await h.click(DistrictCb(code="sam", idx=0))
    await h.click(TypeCb(kind=kind))
    await h.text("Mahalla raisi pora talab qilmoqda, 2026-yil dekabr.")


def _user_texts(h: Harness) -> list[str]:
    return [getattr(c, "text", "") or "" for c in h.session.sent_to(USER.id)]


# 5a. An album that crosses the limit part-way warns the user about dropped files.
def test_album_over_limit_warns():
    async def scenario():
        async with Harness() as h:
            h.config = Config(bot_token="x", admin_group_id=GROUP, max_attachments=2)
            h.dp["config"] = h.config
            await _to_attachments(h)
            await asyncio.gather(*(h.photo(f"p{i}", album="A1") for i in range(4)))
            assert any("chegarasiga yetildi" in t for t in _user_texts(h))
            await h.text(texts.BTN_DONE)
            await h.click(ConfirmCb(action="send"))
            (a,) = await h.db.list_user_appeals(USER.id)
            assert len(await h.db.get_attachments(a.id)) == 2

    asyncio.run(scenario())


# 5b. A file that arrives after «Davom etish» is refused, not silently added.
def test_late_attachment_after_done_is_refused():
    async def scenario():
        async with Harness() as h:
            await _to_attachments(h)
            await h.photo("p1")
            await h.text(texts.BTN_DONE)
            await h.photo("late")  # arrives in confirm state
            await h.click(ConfirmCb(action="send"))
            (a,) = await h.db.list_user_appeals(USER.id)
            assert [x.file_id for x in await h.db.get_attachments(a.id)] == ["p1"]

    asyncio.run(scenario())


def test_late_album_item_waiting_on_lock_is_refused():
    async def scenario():
        from bot.handlers.appeal import _locks

        async with Harness() as h:
            await _to_attachments(h)
            lock = _locks[USER.id]
            await lock.acquire()  # hold the lock so the photo queues behind «Davom etish»
            done = asyncio.create_task(h.text(texts.BTN_DONE))
            await asyncio.sleep(0.01)
            photo = asyncio.create_task(h.photo("queued"))
            await asyncio.sleep(0.01)
            lock.release()
            await asyncio.gather(photo, done)
            await h.click(ConfirmCb(action="send"))
            (a,) = await h.db.list_user_appeals(USER.id)
            preview = next(t for t in _user_texts(h) if "Murojaatni tekshiring" in t)
            files = len(await h.db.get_attachments(a.id))
            assert f"Ilovalar: {files} ta" in preview

    asyncio.run(scenario())


# 6. Anonymous documents reach the group under a neutral name, never the original one.
def test_anonymous_document_is_renamed():
    async def scenario():
        session = FilesSession()
        h = Harness()
        h.session = session
        h.bot = type(h.bot)("42:TEST", session=session)
        async with h:
            await _to_attachments(h)
            doc = Document(
                file_id="d1", file_unique_id="d1", file_name="Aliyev_Vali_ariza.pdf", file_size=10
            )
            msg = h._message(document=doc)
            await h.dp.feed_update(h.bot, Update(update_id=next(h.ids), message=msg))
            await h.text(texts.BTN_DONE)
            await h.click(ConfirmCb(action="send"))

            docs = [c for c in session.sent_to(GROUP) if isinstance(c, SendDocument)]
            assert len(docs) == 1
            assert isinstance(docs[0].document, BufferedInputFile)
            assert docs[0].document.filename == "murojaat_000001_1.pdf"
            assert "Aliyev" not in " ".join(repr(c) for c in session.sent_to(GROUP))

    asyncio.run(scenario())


def test_anonymous_big_document_is_refused():
    async def scenario():
        async with Harness() as h:
            await _to_attachments(h)
            doc = Document(file_id="big", file_unique_id="big", file_size=25 * 1024 * 1024)
            msg = h._message(document=doc)
            await h.dp.feed_update(h.bot, Update(update_id=next(h.ids), message=msg))
            assert any("20 MB" in t for t in _user_texts(h))
            await h.text(texts.BTN_DONE)
            await h.click(ConfirmCb(action="send"))
            (a,) = await h.db.list_user_appeals(USER.id)
            assert await h.db.get_attachments(a.id) == []

    asyncio.run(scenario())


# 7. Declining consent withdraws consent given earlier.
def test_decline_revokes_consent():
    async def scenario():
        async with Harness() as h:
            await h.click(ConsentCb(agree="1"))
            assert await h.db.has_consent(USER.id)
            await h.click(ConsentCb(agree="0"))
            assert not await h.db.has_consent(USER.id)
            await h.text(texts.BTN_NEW)
            assert any(texts.CONSENT_REQUIRED in t for t in _user_texts(h))

    asyncio.run(scenario())
