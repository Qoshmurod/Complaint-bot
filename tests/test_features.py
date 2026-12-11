"""Disk alerts, local copies with SHA-256, "write about this appeal", Redis FSM storage."""
import asyncio
import errno
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import AnswerCallbackQuery, GetFile, SendMediaGroup, SendMessage, SendVideo
from aiogram.types import File, Video

from bot import texts
from bot.config import Config, _thresholds
from bot.db import STORE_MAX_ATTEMPTS, Attachment, Database
from bot.handlers import dialog
from bot.keyboards import ConfirmCb, ConsentCb, DistrictCb, RegionCb, TypeCb, WriteCb
from bot.main import make_storage
from bot.services import disk as disk_mod
from bot.services import storage
from bot.services.disk import DiskMonitor, DiskUsage
from bot.services.storage import MAX_DOWNLOAD_BYTES, DiskFullError, store_pending
from tests.test_flow import GROUP, GROUP_CHAT, USER, FakeSession, Harness

BIG = MAX_DOWNLOAD_BYTES + 1


def content(file_id: str) -> bytes:
    return f"bytes of {file_id}".encode()


def sha(file_id: str) -> str:
    return hashlib.sha256(content(file_id)).hexdigest()


class StoreSession(FakeSession):
    """FakeSession that serves getFile and downloads, with optional failures."""

    def __init__(self, fail=(), too_big=()):
        super().__init__()
        self.fail = set(fail)
        self.too_big = set(too_big)

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetFile):
            self.calls.append(method)
            fid = method.file_id
            if fid in self.fail:
                raise TelegramNetworkError(method=method, message="timeout")
            if fid in self.too_big:
                raise TelegramBadRequest(method=method, message="Bad Request: file is too big")
            return File(
                file_id=fid, file_unique_id=fid, file_size=len(content(fid)),
                file_path=f"photos/{fid}.jpg",
            )
        return await super().make_request(bot, method, timeout)

    async def stream_content(self, url, **kw):
        yield content(url.rsplit("/", 1)[-1].split(".")[0])

    def get_files(self):
        return [c.file_id for c in self.calls if isinstance(c, GetFile)]


class FeatureHarness(Harness):
    def __init__(self, session=None, **config):
        super().__init__()
        self.session = session or StoreSession()
        self.bot = type(self.bot)("42:TEST", session=self.session)
        self.config = Config(bot_token="x", admin_group_id=GROUP, **config)

    async def __aenter__(self):
        await super().__aenter__()
        dialog._locks.clear()
        dialog._last_album.clear()
        return self

    async def video(self, file_id, size):
        msg = self._message(
            video=Video(
                file_id=file_id, file_unique_id=file_id, width=1920, height=1080,
                duration=300, file_size=size,
            )
        )
        await self.feed(msg)

    async def feed(self, msg):
        from aiogram.types import Update

        await self.dp.feed_update(self.bot, Update(update_id=next(self.ids), message=msg))

    async def fill_form(self, photos=(), videos=()):
        """Anonymous appeal up to the preview (confirm step)."""
        await self.click(ConsentCb(agree="1"))
        await self.text(texts.BTN_NEW)
        await self.click(RegionCb(code="sam"))
        await self.click(DistrictCb(code="sam", idx=0))
        await self.click(TypeCb(kind="anon"))
        await self.text("Mahalla raisi pora talab qilmoqda, 2026-yil dekabr.")
        for p in photos:
            await self.photo(p)
        for v, size in videos:
            await self.video(v, size)
        await self.text(texts.BTN_DONE)

    def texts_to(self, chat_id):
        return [c.text for c in self.session.sent_to(chat_id) if isinstance(c, SendMessage)]


# --- 1. Disk alerts ------------------------------------------------------------
def _usage(pct: float) -> DiskUsage:
    total = 100 * 1024**3
    used = int(total * pct / 100)
    return DiskUsage(total=total, used=used, free=total - used)


def test_disk_alert_once_per_threshold_crossing():
    async def scenario():
        async with FeatureHarness() as h:
            mon = DiskMonitor(h.config)
            seen = []
            for pct in (50, 81, 85, 82, 91, 95, 85, 79, 70, 81):
                seen.append(await mon.check(h.bot, _usage(pct)))
            # 80 at 81%; 90 at 91%; back under 90 (85%) then under 80 (70%) re-arms 80.
            assert seen == [None, 80, None, None, 90, None, None, None, None, 80]
            alerts = h.texts_to(GROUP)
            assert len(alerts) == 3
            assert "81% to'ldi" in alerts[0] and "chegara: 80%" in alerts[0]
            assert "chegara: 90%" in alerts[1]

    asyncio.run(scenario())


def test_disk_alert_hovering_at_threshold_does_not_repeat():
    async def scenario():
        async with FeatureHarness() as h:
            mon = DiskMonitor(h.config)
            for pct in (80.1, 79.5, 80.2, 79.0, 80.5):
                await mon.check(h.bot, _usage(pct))
            assert len(h.texts_to(GROUP)) == 1

    asyncio.run(scenario())


def test_disk_alert_retried_when_send_fails():
    class Failing(StoreSession):
        broken = True

        async def make_request(self, bot, method, timeout=None):
            if isinstance(method, SendMessage) and self.broken:
                raise TelegramNetworkError(method=method, message="down")
            return await super().make_request(bot, method, timeout)

    async def scenario():
        async with FeatureHarness(session=Failing()) as h:
            mon = DiskMonitor(h.config)
            assert await mon.check(h.bot, _usage(85)) is None
            h.session.broken = False
            assert await mon.check(h.bot, _usage(85)) == 80

    asyncio.run(scenario())


def test_disk_thresholds_from_env():
    assert _thresholds("90, 80") == (80, 90)
    assert _thresholds("75") == (75,)
    with pytest.raises(RuntimeError):
        _thresholds("80,150")


def test_disk_full_alert_is_rate_limited(monkeypatch):
    async def scenario():
        async with FeatureHarness() as h:
            mon = DiskMonitor(h.config)
            assert await mon.alert_full(h.bot)
            assert not await mon.alert_full(h.bot)
            monkeypatch.setattr(disk_mod, "FULL_ALERT_EVERY_SEC", 0)
            assert await mon.alert_full(h.bot)
            assert len(h.texts_to(GROUP)) == 2

    asyncio.run(scenario())


def test_disk_full_on_submit_keeps_the_appeal_for_a_retry(monkeypatch):
    async def scenario():
        async with FeatureHarness() as h:
            await h.fill_form(photos=["p1"])
            real_free = storage.free_bytes
            monkeypatch.setattr(storage, "free_bytes", lambda _path: 0)
            await h.click(ConfirmCb(action="send"))

            assert await h.db.list_user_appeals(USER.id) == []
            assert texts.DISK_FULL_USER in h.texts_to(USER.id)
            assert any("Disk to'lgan" in t for t in h.texts_to(GROUP))
            assert not list(Path(h.config.files_dir).rglob("*.*"))

            # Room again: the same "Yuborish" works, with nothing lost.
            monkeypatch.setattr(storage, "free_bytes", real_free)
            await h.click(ConfirmCb(action="send"))
            (a,) = await h.db.list_user_appeals(USER.id)
            (att,) = await h.db.get_attachments(a.id)
            assert att.store_status == "stored" and att.sha256 == sha("p1")

    asyncio.run(scenario())


def test_real_enospc_removes_partial_file(monkeypatch):
    def full(*_a, **_kw):
        raise OSError(errno.ENOSPC, "No space left on device")

    async def scenario():
        async with FeatureHarness() as h:
            monkeypatch.setattr(storage.os, "replace", full)
            with pytest.raises(DiskFullError):
                await storage.store_file(h.bot, h.config, "p1")
            assert not [p for p in Path(h.config.files_dir).rglob("*") if p.is_file()]

    asyncio.run(scenario())


# --- 2. Local copies with SHA-256 -------------------------------------------------
def test_small_files_stored_with_sha256_large_kept_as_file_id():
    async def scenario():
        async with FeatureHarness() as h:
            await h.fill_form(photos=["p1", "p2"], videos=[("v_big", BIG)])
            await h.click(ConfirmCb(action="send"))

            (a,) = await h.db.list_user_appeals(USER.id)
            atts = await h.db.get_attachments(a.id)
            assert [x.store_status for x in atts] == ["stored", "stored", "remote"]
            for x, fid in zip(atts[:2], ("p1", "p2")):
                assert x.sha256 == sha(fid)
                assert x.file_unique_id == fid
                assert Path(x.local_path).read_bytes() == content(fid)
                assert x.local_path.startswith(h.config.files_dir)
            big = atts[2]
            assert (big.local_path, big.sha256, big.file_size) == (None, None, BIG)
            # The large video is never downloaded, but still reaches the group by file_id.
            assert "v_big" not in h.session.get_files()
            sent_media = [
                m.media for c in h.session.sent_to(GROUP) if isinstance(c, SendMediaGroup)
                for m in c.media
            ] + [c.video for c in h.session.sent_to(GROUP) if isinstance(c, SendVideo)]
            assert "v_big" in sent_media
            assert not list(Path(h.config.files_dir).rglob("*.part"))

    asyncio.run(scenario())


def test_failed_download_retried_then_given_up():
    async def scenario():
        async with FeatureHarness(session=StoreSession(fail={"p1"})) as h:
            await h.fill_form(photos=["p1", "p2"])
            await h.click(ConfirmCb(action="send"))
            (a,) = await h.db.list_user_appeals(USER.id)
            first, second = await h.db.get_attachments(a.id)
            # The appeal is saved and delivered anyway; the file waits for a retry.
            assert a.group_message_id is not None
            assert (first.store_status, second.store_status) == ("pending", "stored")

            for _ in range(STORE_MAX_ATTEMPTS - 1):
                assert await store_pending(h.bot, h.config, h.db) == 0
            assert (await h.db.get_attachments(a.id))[0].store_status == "pending"
            await store_pending(h.bot, h.config, h.db)
            assert (await h.db.get_attachments(a.id))[0].store_status == "failed"

            # Once the network works, a pending file is stored by the background job.
            h.session.fail.clear()
            await h.db.conn.execute(
                "UPDATE attachments SET store_status = 'pending' WHERE file_id = 'p1'"
            )
            await h.db.conn.commit()
            assert await store_pending(h.bot, h.config, h.db) == 1
            first = (await h.db.get_attachments(a.id))[0]
            assert (first.store_status, first.sha256) == ("stored", sha("p1"))

    asyncio.run(scenario())


def test_file_reported_too_big_by_telegram_kept_as_file_id():
    async def scenario():
        async with FeatureHarness(session=StoreSession(too_big={"d1"})) as h:
            (stored,) = await storage.store_attachments(
                h.bot, h.config, [Attachment("document", "d1")]
            )
            assert (stored.store_status, stored.local_path) == ("remote", None)

    asyncio.run(scenario())


def test_old_attachments_table_is_migrated(tmp_path):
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
        CREATE TABLE attachments (id INTEGER PRIMARY KEY AUTOINCREMENT,
            appeal_id INTEGER NOT NULL REFERENCES appeals (id) ON DELETE CASCADE,
            kind TEXT NOT NULL, file_id TEXT NOT NULL, caption TEXT);
        INSERT INTO appeals VALUES (1, 5, 1, 'R', 'D', NULL, NULL, 'body', 'new',
            '2026-12-01T10:00:00+00:00', '2026-12-01T10:00:00+00:00', 77);
        INSERT INTO attachments (appeal_id, kind, file_id, caption) VALUES (1, 'photo', 'old1', 'c');
        """
    )
    con.commit()
    con.close()

    async def scenario():
        db = Database(str(path))
        await db.connect()
        (att,) = await db.get_attachments(1)
        assert (att.file_id, att.caption, att.store_status, att.sha256) == ("old1", "c", "pending", None)
        await db.close()
        await db.connect()  # second start: nothing left to migrate
        assert len(await db.list_pending_attachments()) == 1
        await db.close()

    asyncio.run(scenario())


# --- 3. "Write about this appeal" from My appeals --------------------------------
async def _appeal(h, status="new"):
    a = await h.db.create_appeal(
        user_id=USER.id, is_anonymous=True, region="R", district="D",
        body="Pora talab qilinmoqda, batafsil matn.", full_name=None, phone=None,
        attachments=[],
    )
    await h.db.set_group_message(a.id, 900 + a.id)
    if status != "new":
        await h.db.set_status(a.id, status)
    return await h.db.get_appeal(a.id)


def _alerts(h):
    return [c.text for c in h.session.calls if isinstance(c, AnswerCallbackQuery) and c.show_alert]


def test_my_appeals_has_write_buttons_for_open_appeals_only():
    async def scenario():
        async with FeatureHarness() as h:
            open_a = await _appeal(h)
            await _appeal(h, status="resolved")
            await h.text("/status")
            (msg,) = [c for c in h.session.sent_to(USER.id) if isinstance(c, SendMessage)]
            buttons = [b for row in msg.reply_markup.inline_keyboard for b in row]
            assert [b.text for b in buttons] == [f"✍️ №{open_a.number} haqida yozish"]
            assert buttons[0].callback_data == WriteCb(appeal_id=open_a.id).pack()

    asyncio.run(scenario())


def test_write_button_sends_messages_to_the_appeal_until_done():
    async def scenario():
        async with FeatureHarness() as h:
            a = await _appeal(h, status="info_needed")
            await h.click(WriteCb(appeal_id=a.id))
            assert any("№000001</b> murojaat bo'yicha" in t for t in h.texts_to(USER.id))

            await h.text("Manzil: Navoiy kochasi 12-uy.")
            await asyncio.gather(*(h.photo(f"w{i}", album="AL") for i in range(2)))
            group = h.session.sent_to(GROUP)
            dumped = " ".join(repr(c) for c in group)
            assert "№000001 — fuqarodan xabar" in dumped
            assert "Manzil: Navoiy kochasi 12-uy." in dumped
            for secret in ("Secret", "Person", "secret_user", str(USER.id)):
                assert secret not in dumped
            # Everything goes under the appeal's header in the group.
            assert all(c.reply_parameters.message_id == a.group_message_id for c in group
                       if getattr(c, "reply_parameters", None))
            rows = await h.db.list_dialog(a.id)
            assert [r.direction for r in rows] == ["from_user"] * 3
            # The citizen answered an "info needed" question: back to in progress.
            assert (await h.db.get_appeal(a.id)).status == "in_progress"
            # One notice per message/album, not per photo.
            sent_notices = [t for t in h.texts_to(USER.id) if "yuborildi" in t]
            assert len(sent_notices) == 2

            await h.text(texts.BTN_WRITE_DONE)
            assert texts.WRITE_DONE in h.texts_to(USER.id)
            # Write mode is over: a new message asks which appeal it is about.
            await h.text("Yana bir gap.")
            assert texts.DIALOG_PICK in h.texts_to(USER.id)
            assert len(await h.db.list_dialog(a.id)) == 3

    asyncio.run(scenario())


def test_write_button_refused_for_closed_foreign_or_busy():
    async def scenario():
        async with FeatureHarness() as h:
            closed = await _appeal(h, status="rejected")
            await h.click(WriteCb(appeal_id=closed.id))
            foreign = await h.db.create_appeal(
                user_id=1, is_anonymous=True, region="R", district="D", body="x" * 30,
                full_name=None, phone=None, attachments=[],
            )
            await h.click(WriteCb(appeal_id=foreign.id))
            alerts = _alerts(h)
            assert "yopilgan" in alerts[0] and alerts[1] == "Ruxsat yo'q"

            # Mid-form: the button does not wipe the half-filled appeal.
            open_a = await _appeal(h)
            await h.click(ConsentCb(agree="1"))
            await h.text(texts.BTN_NEW)
            await h.click(WriteCb(appeal_id=open_a.id))
            assert _alerts(h)[-1] == texts.WRITE_BUSY
            await h.click(RegionCb(code="sam"))  # form still alive
            assert any("Samarqand" in (getattr(c, "text", "") or "") for c in h.session.calls)

    asyncio.run(scenario())


def test_write_mode_respects_daily_limit_and_closing():
    async def scenario():
        async with FeatureHarness(dialog_daily_limit=1) as h:
            a = await _appeal(h)
            await h.click(WriteCb(appeal_id=a.id))
            await h.text("Birinchi xabar matni.")
            await h.text("Ikkinchi xabar matni.")
            assert len(await h.db.list_dialog(a.id)) == 1
            assert any("1 tadan ortiq xabar" in t for t in h.texts_to(USER.id))

            await h.db.set_status(a.id, "resolved")
            await h.text("Uchinchi xabar.")
            assert any("yopilgan" in t for t in h.texts_to(USER.id))
            # Closed: write mode ends, the next message is not taken for the appeal.
            assert await h.dp.storage.get_state(
                key=_key(h)
            ) is None

    asyncio.run(scenario())


def _key(h):
    from aiogram.fsm.storage.base import StorageKey

    return StorageKey(bot_id=h.bot.id, chat_id=USER.id, user_id=USER.id)


def test_cancel_leaves_write_mode():
    async def scenario():
        async with FeatureHarness() as h:
            a = await _appeal(h)
            await h.click(WriteCb(appeal_id=a.id))
            await h.text("/cancel")
            assert texts.WRITE_DONE in h.texts_to(USER.id)
            assert await h.dp.storage.get_state(key=_key(h)) is None
            assert await h.db.list_dialog(a.id) == []

    asyncio.run(scenario())


# --- 2b. Conversation files get the same storage rules ---------------------------
async def _operator_file(h, a, file_id, name="operator_name.pdf"):
    from aiogram.types import Document, Message, User

    op = User(id=777000123, is_bot=False, first_name="Operator")
    header = Message(
        message_id=a.group_message_id, date=_now(), chat=GROUP_CHAT,
        from_user=User(id=555, is_bot=True, first_name="Bot"), text="…",
    )
    await h.feed(
        h._message(
            chat=GROUP_CHAT, user=op, reply_to_message=header,
            document=Document(file_id=file_id, file_unique_id=file_id, file_name=name),
        )
    )


def _now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


def test_conversation_files_stored_with_sha256_both_ways():
    async def scenario():
        async with FeatureHarness() as h:
            a = await _appeal(h)
            await h.click(WriteCb(appeal_id=a.id))
            await h.photo("cp1")
            await h.text("Matnli xabar, fayl yo'q.")
            await h.video("cv_big", BIG)
            await _operator_file(h, a, "od1")

            rows = {r.file_id or r.text: r for r in await h.db.list_dialog(a.id)}
            photo, text, video, doc = (
                rows["cp1"], rows["Matnli xabar, fayl yo'q."], rows["cv_big"], rows["od1"]
            )
            assert (photo.store_status, photo.sha256) == ("stored", sha("cp1"))
            assert Path(photo.local_path).read_bytes() == content("cp1")
            assert text.store_status is None and text.sha256 is None
            assert (video.store_status, video.local_path, video.file_size) == ("remote", None, BIG)
            assert "cv_big" not in h.session.get_files()
            assert (doc.direction, doc.store_status, doc.sha256) == ("to_user", "stored", sha("od1"))
            # The operator's document reaches the citizen renamed, from the local copy.
            from aiogram.methods import SendDocument

            (sent,) = [c for c in h.session.sent_to(USER.id) if isinstance(c, SendDocument)]
            assert sent.document.filename.startswith("javob_000001")
            assert sent.document.data == content("od1")

    asyncio.run(scenario())


def test_conversation_disk_full_sends_nothing(monkeypatch):
    async def scenario():
        async with FeatureHarness() as h:
            a = await _appeal(h)
            await h.click(WriteCb(appeal_id=a.id))
            monkeypatch.setattr(storage, "free_bytes", lambda _path: 0)
            group_before = len(h.session.sent_to(GROUP))
            await h.photo("cp1")
            assert texts.DIALOG_DISK_FULL in " ".join(h.texts_to(USER.id))
            group_new = h.session.sent_to(GROUP)[group_before:]
            # Only the admin alert reaches the group, not the citizen's photo.
            assert len(group_new) == 1 and "Disk to'lgan" in group_new[0].text

            user_before = len(h.session.sent_to(USER.id))
            await _operator_file(h, a, "od1")
            assert h.session.sent_to(USER.id)[user_before:] == []
            assert any(
                getattr(c, "text", None) == texts.DIALOG_OP_DISK_FULL
                for c in h.session.sent_to(GROUP)
            )
            assert await h.db.list_dialog(a.id) == []

    asyncio.run(scenario())


def test_conversation_failed_download_retried_by_background_job():
    async def scenario():
        async with FeatureHarness(session=StoreSession(fail={"cp1"})) as h:
            a = await _appeal(h)
            await h.click(WriteCb(appeal_id=a.id))
            await h.photo("cp1")
            (row,) = await h.db.list_dialog(a.id)
            assert row.store_status == "pending"  # posted anyway, by file_id
            h.session.fail.clear()
            assert await store_pending(h.bot, h.config, h.db) == 1
            (row,) = await h.db.list_dialog(a.id)
            assert (row.store_status, row.sha256) == ("stored", sha("cp1"))

    asyncio.run(scenario())


def test_old_messages_with_files_are_migrated_to_pending(tmp_path):
    path = tmp_path / "old.db"

    async def scenario():
        db = Database(str(path))
        await db.connect()
        a = await db.create_appeal(
            user_id=5, is_anonymous=True, region="R", district="D", body="b" * 30,
            full_name=None, phone=None, attachments=[],
        )
        await db.close()
        # Simulate the previous version: messages without the storage columns.
        con = sqlite3.connect(path)
        con.executescript(
            """
            DROP TABLE message_refs; DROP TABLE messages;
            CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT,
                appeal_id INTEGER NOT NULL, direction TEXT NOT NULL, kind TEXT NOT NULL,
                text TEXT, file_id TEXT, group_message_id INTEGER NOT NULL,
                user_message_id INTEGER, staff_id INTEGER, created_at TEXT NOT NULL);
            CREATE TABLE message_refs (chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
                dialog_id INTEGER NOT NULL, PRIMARY KEY (chat_id, message_id));
            """
        )
        con.execute(
            "INSERT INTO messages (appeal_id, direction, kind, text, file_id, group_message_id,"
            " user_message_id, created_at) VALUES (?, 'from_user', 'photo', 'c', 'mp1', 1, 2,"
            " '2026-12-01T10:00:00+00:00'), (?, 'from_user', 'text', 'hi', NULL, 3, 4,"
            " '2026-12-01T10:00:00+00:00')",
            (a.id, a.id),
        )
        con.commit()
        con.close()

        await db.connect()
        photo, text = await db.list_dialog(a.id)
        assert (photo.store_status, text.store_status) == ("pending", None)
        (pending,) = await db.list_pending_attachments()
        assert (pending.table, pending.attachment.file_id) == ("messages", "mp1")
        await db.close()

    asyncio.run(scenario())


# --- 4. Redis FSM storage ------------------------------------------------------
def test_storage_choice_follows_redis_url():
    from aiogram.fsm.storage.redis import RedisStorage

    assert isinstance(make_storage(Config(bot_token="x", admin_group_id=1)), MemoryStorage)
    s = make_storage(Config(bot_token="x", admin_group_id=1, redis_url="redis://localhost:6379/0"))
    assert isinstance(s, RedisStorage)


class JsonStorage(MemoryStorage):
    """MemoryStorage that keeps data as JSON, like RedisStorage does."""

    async def set_data(self, key, data):
        await super().set_data(key, json.loads(json.dumps(data)))


def _full_flow_with(storage_obj):
    async def scenario():
        h = FeatureHarness()
        h.storage = storage_obj
        async with h:
            await h.fill_form(photos=["p1"], videos=[("v_big", BIG)])
            await h.click(ConfirmCb(action="send"))
            (a,) = await h.db.list_user_appeals(USER.id)
            assert len(await h.db.get_attachments(a.id)) == 2
            await h.text("Javobsiz yozilgan xabar matni.")  # pending pick, kept in FSM data
            await h.click(WriteCb(appeal_id=a.id))
            await h.text("Qo'shimcha ma'lumot matni.")
            assert len(await h.db.list_dialog(a.id)) == 1
        await storage_obj.close()

    asyncio.run(scenario())


def test_fsm_data_is_json_serialisable_for_redis():
    _full_flow_with(JsonStorage())


def test_full_flow_on_redis_storage():
    fakeredis = pytest.importorskip("fakeredis")
    from aiogram.fsm.storage.redis import RedisStorage

    _full_flow_with(RedisStorage(redis=fakeredis.FakeAsyncRedis()))
