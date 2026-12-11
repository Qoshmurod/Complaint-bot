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
| 7 | Two-way messages between operators and the citizen, through the bot | `handlers/dialog.py` |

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
Status buttons: *Qabul qilindi / Ko'rib chiqilmoqda / Ma'lumot kerak / Hal qilindi / Rad etildi*.
Changing status edits the header and notifies the citizen.

## Two-way messages

**Operator → citizen.** In the control group, reply to an appeal's header (or to any
message of its conversation) with text, a photo, video, document, voice, audio or video
note. The bot sends it to the citizen as *"№000123 bo'yicha javob"* from the bot itself:
the operator's name is never shown. A 👍 reaction on the operator's message means it was
delivered; if the citizen blocked the bot, the group gets a warning instead.

- Replies starting with `#note` are internal notes: saved with the appeal (with the
  operator's Telegram id, for internal audit) and never sent to the citizen. The bot
  marks them with ✍.
- Commands (e.g. `/id`), messages from other bots and replies in other chats are ignored.
- Operators can still write after the appeal is closed (e.g. a final explanation).

**Citizen → operators.** The citizen replies (*Reply*) to the bot's message. The bot posts
it in the group as a reply under the appeal header, as *"№000123 — fuqarodan xabar"*,
with no sender identity. The operator can reply to that message to continue.

- Only while the appeal is open: once it is *Hal qilindi* or *Rad etildi*, the citizen
  is told it is closed and offered a new appeal.
- A reply to an appeal in *Ma'lumot kerak* (info needed) moves it back to
  *Ko'rib chiqilmoqda*, and the group header is updated.
- At most `DIALOG_DAILY_LIMIT` messages per appeal per 24 hours (default 20; each album
  item counts as one). Over the limit, the citizen is told when they can write again.
- A message sent **without Reply**: if the citizen has open appeals, the bot asks which
  one it is about (buttons; several messages in a row wait for one answer, up to 10,
  for an hour). With no open appeal, the bot offers to start a new one.
- Text up to 3500 characters; captions must fit Telegram's 1024 limit with the header.

**Storage.** Every delivered message and internal note is stored in `messages`
(appeal, direction `to_user` / `from_user` / `note`, kind, text, `file_id`, message ids
in the group and in the private chat, operator id, time).
`message_refs` maps every Telegram message of a conversation, on both sides, to its row,
so a reply to any of them finds the appeal. Tables are created on start. An existing
database is upgraded automatically on start: `appeals` is rebuilt once to allow the new
`info_needed` status, keeping all rows and ids. Back up `data/appeals.db` first.

**Note:** the bot must be an **admin** of the control group. With privacy mode on, a
non-admin bot only sees replies to its own messages, so replies to an operator's earlier
message would be missed.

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
- Rate limit: `DAILY_LIMIT` appeals per user per 24h; `DIALOG_DAILY_LIMIT` citizen
  messages per appeal per 24h.
- Two-way messages keep the same rules: re-sent by `file_id`, never forwarded; documents
  and audio from anonymous citizens are renamed `murojaat_<number>_xabar.<ext>`, and
  operators' documents and audio are always renamed `javob_<number>.<ext>`, so neither
  side's file names leak. Files of those kinds over 20 MB are refused for that reason.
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

Includes end-to-end tests that drive the real dispatcher with a fake Telegram session
and check that no sender identity leaks into the control group, and (`tests/test_dialog.py`)
that two-way messages route correctly both ways, internal notes stay internal, closed
appeals and the daily limit are enforced, messages without Reply ask which appeal,
old databases migrate, and no operator name or citizen identity crosses sides.
