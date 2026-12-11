# Murojaat Bot

Telegram bot for submitting appeals (anonymous or open) to a control group.
Stack: Python 3.11+, aiogram 3, SQLite (aiosqlite).

## Features

| # | Feature | Where |
|---|---------|-------|
| 1 | `/start`: purpose, procedure, legal disclaimer + consent button | `handlers/start.py`, `texts.py` |
| 2 | Region → district/city selection (inline buttons, back navigation) | `regions.py`, `handlers/appeal.py` |
| 3 | Anonymous / open mode (full name, phone: optional or required) | `handlers/appeal.py` |
| 4 | Attachments: photo, video, document, voice, audio, video note (albums supported) | `handlers/appeal.py` |
| 5 | Real-time delivery to the control group, formatted, with status buttons | `services/delivery.py`, `handlers/admin.py` |
| 6 | Confirmation with appeal number; status change notifications; `/status` list | `handlers/appeal.py`, `handlers/status.py` |

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill BOT_TOKEN and ADMIN_GROUP_ID
python -m bot.main
```

Getting `ADMIN_GROUP_ID`: add the bot to the control group (as admin), run the bot,
send `/id` in the group, put the number into `.env`, restart.

## User flow

`/start` → consent → **📝 Murojaat yuborish** → region → district → anonymous/open →
(name → phone) → text (20–3500 chars) → attachments (≤10) → preview → **Yuborish** → number `№000123`.

Commands: `/start`, `/new`, `/status`, `/cancel`, `/help`; in group: `/id`.

## Control group

Each appeal is posted as a header message (region, type, date/time in Asia/Tashkent,
attachment count, status, text, hashtag `#murojaat000123`) with attachments as replies.
Status buttons: *Qabul qilindi / Ko'rib chiqilmoqda / Hal qilindi / Rad etildi*.
Changing status edits the header and notifies the citizen.

## Security & privacy

- Anonymous appeals: name/phone are never stored (enforced by a DB `CHECK`), and nothing
  identifying the sender is posted to the group.
- Attachments are re-sent by `file_id`, never forwarded → no "Forwarded from" header.
- For anonymous appeals, documents and audio are downloaded and re-uploaded as
  `murojaat_<number>_<n>.<ext>`, so the original file name and audio title never reach
  the group. Anonymous documents/audio over 20 MB (Bot API download limit) are refused.
- The Telegram user id **is** stored for anonymous appeals so the bot can send status
  updates. This is disclosed in the disclaimer. Restrict access to the DB file.
- Anonymous users are warned that files sent as *documents* keep EXIF/GPS metadata.
- All user input is HTML-escaped; only the sender's own contact is accepted as phone.
- Status buttons work only inside `ADMIN_GROUP_ID`. Keep that group private.
- Rate limit: `DAILY_LIMIT` appeals per user per 24h.
- If delivery to the group fails, the appeal stays in the DB and is retried every 5 minutes.

## Production notes

- `MemoryStorage` loses half-filled forms on restart; switch to `RedisStorage` for prod.
- Have the legal text in `bot/texts.py` reviewed by a lawyer.
- Back up `data/appeals.db`.

## Tests

```bash
pip install pytest
python -m pytest -q
```

Includes an end-to-end test that drives the real dispatcher with a fake Telegram session
and checks that no sender identity leaks into the control group.
