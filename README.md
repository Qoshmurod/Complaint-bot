# Murojaat Bot

Telegram bot for submitting appeals (anonymous or open) to a control group.
Stack: Python 3.11+, aiogram 3, SQLite (aiosqlite), optional Redis for FSM state.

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
| 8 | "Write about this appeal" buttons in *Mening murojaatlarim* | `handlers/status.py`, `handlers/dialog.py` |
| 9 | Local copies of files up to 20 MB with SHA-256, recorded on receipt | `services/storage.py` |
| 10 | Disk usage alerts to the control group (80% / 90%), disk-full protection | `services/disk.py` |
| 11 | FSM state in Redis when `REDIS_URL` is set (forms survive restarts) | `main.py` |

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill BOT_TOKEN and ADMIN_GROUP_ID
python -m bot.main
```

Getting `ADMIN_GROUP_ID`: add the bot to the control group (as admin), run the bot,
send `/id` in the group, put the number into `.env`, restart.

### Redis (recommended for production)

Without Redis the bot keeps FSM state (half-filled appeal forms, the "write about this
appeal" mode, messages waiting for the citizen to pick an appeal) in memory, and a
restart loses it. With `REDIS_URL` set, that state lives in Redis and survives restarts.

```bash
sudo apt install redis-server            # Ubuntu/Debian; Redis listens on 127.0.0.1:6379
sudo systemctl enable --now redis-server
redis-cli ping                           # -> PONG
echo 'REDIS_URL=redis://localhost:6379/0' >> .env
```

The bot pings Redis on start and stops with an error if it cannot reach it. Keep Redis
bound to localhost (the default): the state holds appeal drafts. Leave `REDIS_URL` empty
to use memory storage (fine for local testing).

## User flow

`/start` → consent → **📝 Murojaat yuborish** → region → district → anonymous/open →
(name → phone) → text (20–3500 chars) → attachments (≤10) → preview → **Yuborish** → number `№000123`.

Commands: `/start`, `/new`, `/status`, `/cancel`, `/help`; in group: `/id`.

**Write about this appeal.** `/status` (*📋 Mening murojaatlarim*) lists the citizen's
last 10 appeals. Each open appeal gets a button *✍️ №000123 haqida yozish*. Pressing it
opens a write mode: every text, photo, video, document or voice message the citizen sends
goes to that appeal, the same way as a Reply would (see *Two-way messages*: same daily
limit, same length rules, no identity in the group). *✅ Tugatish* or `/cancel` ends it.
Closed appeals get no button; a button pressed after the appeal was closed is refused.
The button is refused mid-form, so a half-filled appeal is never wiped.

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

## Files: local copies and SHA-256

Pilot mode uses the standard cloud Bot API, which lets a bot download files only up to
20 MB. When the citizen presses *Yuborish*:

- every attachment up to 20 MB (photos, documents, voice, videos up to about 2 minutes)
  is downloaded to `FILES_DIR/<YYYY-MM>/<random>.<ext>`, and its **SHA-256 is computed
  while it downloads**, before anything else touches it. `attachments` stores
  `local_path`, `sha256`, `file_size`, `file_unique_id` and `store_status = 'stored'`;
- larger files are not downloaded: they keep their `file_id` only, with
  `store_status = 'remote'` (no local copy, no hash). They still reach the group by
  `file_id`, so operators can watch them in Telegram. **Do not change the bot token
  during the pilot**: these files only work through this bot;
- if a download fails (network, Telegram), the appeal is saved and delivered anyway,
  the file stays `pending` and the background job retries it every 5 minutes, up to 5
  times (then `failed`, `file_id` only).

The group always gets files by `file_id`; anonymous documents and audio are renamed from
the local copy when there is one.

Files in **two-way messages** follow the same rules, in both directions and in `#note`
notes: up to 20 MB they are saved and hashed *before* anything is sent (columns
`local_path`, `sha256`, `file_size`, `file_unique_id`, `store_status` in `messages`;
`store_status` is empty for text messages), larger ones keep `file_id` only. If the disk
is full, the message is not sent: the citizen is asked to send it again later, an
operator gets a warning reply in the group, and the admins get the disk-full alert.

An existing database is upgraded on start: the new columns are added to `attachments`
and `messages`, and old rows with a file get `pending`, so the background job downloads
and hashes old files too.

## Disk alerts and disk-full protection

- Every `DISK_CHECK_INTERVAL_SEC` (default 300) the bot checks the disk that holds
  `FILES_DIR`. When usage crosses a threshold in `DISK_ALERT_THRESHOLDS` (default
  `80,90`), it posts one alert to the control group. It alerts again only after usage
  drops about 2 points below that threshold and crosses it again. After a restart, a
  disk that is still above a threshold is reported once more.
- A download that would leave less than `DISK_MIN_FREE_MB` (default 500) free, or that
  fails with "no space left on device", counts as **disk full**. Nothing is lost: no
  appeal is saved, the citizen is told to press *Yuborish* again later (the form is kept),
  and the group gets an alert (at most one every 10 minutes).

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

- Set `REDIS_URL` in production (see *Redis*); without it half-filled forms are lost on restart.
- Back up `FILES_DIR` (default `data/files`) together with the database.
- Have the legal text in `bot/texts.py` reviewed by a lawyer.
- Back up `data/appeals.db`.

## Tests

```bash
pip install pytest fakeredis   # fakeredis is optional: one Redis test is skipped without it
python -m pytest -q
```

Includes end-to-end tests that drive the real dispatcher with a fake Telegram session
and check that no sender identity leaks into the control group, and (`tests/test_dialog.py`)
that two-way messages route correctly both ways, internal notes stay internal, closed
appeals and the daily limit are enforced, messages without Reply ask which appeal,
old databases migrate, and no operator name or citizen identity crosses sides.
`tests/test_features.py` covers disk alerts and disk-full handling, local copies with
SHA-256 (appeal attachments and two-way message files), the "write about this appeal" button, and FSM state stored as JSON (Redis).
