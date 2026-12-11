import asyncio
from datetime import timedelta

import pytest

from bot.db import Attachment, Database, utcnow
from bot.handlers.appeal import normalize_phone
from bot.keyboards import DistrictCb, StatusCb, districts_kb, regions_kb
from bot.regions import REGIONS
from bot.services.delivery import format_group_message


def run(coro):
    return asyncio.run(coro)


async def make_db() -> Database:
    db = Database(":memory:")
    await db.connect()
    return db


def test_callback_data_fits_telegram_limit():
    regions_kb()
    for code, (_, districts) in REGIONS.items():
        assert len(districts) == len(set(districts)), code
        districts_kb(code)
        for idx in range(len(districts)):
            assert len(DistrictCb(code=code, idx=idx).pack().encode()) <= 64
    assert len(StatusCb(appeal_id=10**9, status="in_progress").pack().encode()) <= 64


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("+998 90 123-45-67", "+998901234567"),
        ("998901234567", "+998901234567"),
        ("901234567", "+998901234567"),
        ("12345", None),
        ("+7 900 123 45 67", None),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


def test_db_lifecycle():
    async def scenario():
        db = await make_db()
        assert not await db.has_consent(1)
        await db.set_consent(1)
        assert await db.has_consent(1)

        a = await db.create_appeal(
            user_id=1, is_anonymous=True, region="R", district="D", body="x" * 30,
            full_name="Leak Name", phone="+998901234567",
            attachments=[Attachment("photo", "f1"), Attachment("voice", "f2", "cap")],
        )
        # Anonymous appeal must not keep personal data even if passed in.
        assert a.full_name is None and a.phone is None
        assert a.number == "000001"
        assert len(await db.get_attachments(a.id)) == 2
        assert await db.count_recent(1) == 1

        updated = await db.set_status(a.id, "accepted")
        assert updated.status == "accepted"
        assert await db.set_status(a.id, "accepted") is None  # no-op
        with pytest.raises(ValueError):
            await db.set_status(a.id, "hacked")

        # Fresh undelivered appeals are skipped, old ones are retried.
        assert await db.list_undelivered() == []
        old = (utcnow() - timedelta(minutes=10)).isoformat()
        await db.conn.execute("UPDATE appeals SET created_at = ?", (old,))
        assert [x.id for x in await db.list_undelivered()] == [a.id]
        await db.set_group_message(a.id, 99)
        assert await db.list_undelivered() == []
        await db.close()

    run(scenario())


def test_group_message_escapes_and_hides_identity():
    async def scenario():
        db = await make_db()
        anon = await db.create_appeal(
            user_id=1, is_anonymous=True, region="R", district="D",
            body="<script>alert(1)</script> & <b>bold</b>", full_name=None, phone=None,
            attachments=[],
        )
        text = format_group_message(anon, 0, "Asia/Tashkent")
        assert "<script>" not in text and "&lt;script&gt;" in text
        assert "F.I.Sh." not in text and "Telefon" not in text

        open_ = await db.create_appeal(
            user_id=2, is_anonymous=False, region="R", district="D", body="b" * 30,
            full_name="Ali <Vali>", phone=None, attachments=[],
        )
        text = format_group_message(open_, 2, "Asia/Tashkent", changed_by="Admin")
        assert "Ali &lt;Vali&gt;" in text and "ko‘rsatilmagan" in text
        await db.close()

    run(scenario())
