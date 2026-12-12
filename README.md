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
| 12 | Responsible person per region; new appeals assigned automatically (`/masul`) | `handlers/stats.py`, `db.py` |
| 13 | Weekly report every Monday + `/hisobot`: counts by region/district, rating with 🟢/🟡/🔴 | `services/report.py` |
| 14 | Access control: owner, super admin, operator and report viewer roles (`/admin`, `/adminlar`); super admins manage operators and report viewers | `handlers/access.py`, `services/access.py` |
| 15 | Deadline extension to one month (extra checking allowed by law), counted in the rating | `handlers/admin.py`, `services/deadline.py` |
| 16 | Period reports in a private chat (week / month / half-year / year) for the owner, super admins and report viewers; a regional responsible person gets their own region only | `handlers/stats.py`, `services/report.py` |
| 17 | Excel (.xlsx) version of every private report: summary, regions, districts, rating, charts | `handlers/stats.py`, `services/excel.py` |

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill BOT_TOKEN, ADMIN_GROUP_ID and OWNER_ID
python -m bot.main
```

Getting `ADMIN_GROUP_ID`: add the bot to the control group (as admin), run the bot,
send `/id` in the group, put the number into `.env`, restart.

Getting `OWNER_ID`: send `/id` to the bot in a **private** chat; it answers with your own
Telegram id. Put it into `.env` as `OWNER_ID`, restart, and press `/start` in the bot once
(otherwise the bot cannot message you with access requests). See *Access control*.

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

Commands: `/start`, `/new`, `/status`, `/cancel`, `/help`, `/id`; staff: `/admin`;
owner and super admins: `/adminlar`; owner, super admins, report viewers and regional responsible persons (own region): `/hisobot` (private chat); in group: `/id`, `/masul`, `/masul_ochir`, `/hisobot`.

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

## Access control

The bot has one **owner** (`OWNER_ID` in `.env`). Nobody can work with appeals unless the
owner or a super admin has approved them. Only the role stored in the bot's database
counts: Telegram group administrator status gives no rights.

| Action | Report viewer | Operator | Super admin | Owner |
|---|:-:|:-:|:-:|:-:|
| Change appeal status (buttons), extend the deadline, reply to the citizen, `#note` | ✘ | ✔ | ✔ | ✔ |
| `/hisobot` (last 7 days) and `/masul` (list) in the control group | ✘ | ✔ | ✔ | ✔ |
| `/hisobot` in a private chat (week / month / half-year / year reports) and Excel | ✔ | ✘ | ✔ | ✔ |
| `/masul` (set), `/masul_ochir` | ✘ | ✘ | ✔ | ✔ |
| Approve/reject requests, give and remove the operator and report viewer roles, `/adminlar` | ✘ | ✘ | ✔ | ✔ |
| Give, remove or change (🔁) the super admin role | ✘ | ✘ | ✘ | ✔ |

The owner has every right. A super admin can do everything an operator and a report
viewer can, and manages operators and report viewers, but never another super admin or
the owner.

A **regional responsible person** (set with `/masul`) also gets, in a private chat,
`/hisobot` and Excel for **their own region(s) only**: region total, its districts,
statuses, outcomes, scores and the rating of that region. Other regions are not shown.
Someone who is also a super admin or report viewer keeps the whole report. The right is
read again on every command and button press, so it ends at once when the person is
removed with `/masul_ochir` or another person takes the region. Being responsible gives
no rights in the control group.

A **report viewer** (*📊 Hisobot ko'ruvchi*) only gets reports from the bot in a private
chat, for example a manager outside the control group. They have no rights in the group,
are not removed from it when the role is taken away, and have no 🔁 button (🔁 only swaps
operator and super admin).

**Getting access.** A staff member opens the bot in a private chat and sends `/admin`.
The owner and every super admin get a message with name, @username, Telegram id and time.
The owner's has four buttons: *👮 Operator*, *⭐ Super admin*, *📊 Hisobot ko'ruvchi*,
*❌ Rad etish*; a super admin's has no *⭐*. The first decision wins; a later press on
another copy answers *Allaqachon hal qilingan*. Both sides are told the result. One waiting
request per person; after a rejection a new request is accepted 24 hours later. If the bot
cannot message anyone, the request stays saved (it is shown in `/adminlar`) and the person
is asked to try later.

**Staff panel.** `/adminlar` (or `/admin` sent by the owner or a super admin) lists staff
with role, date given and who gave it (*berdi: bot egasi* / the super admin's name). The
owner sees everyone; a super admin sees only operators and report viewers, with no *🔁*
and no *⭐*. Per person: *🔁* changes the role (operator ↔ super admin, owner only), *🗑* removes it after
a *✅ Ha / ❌ Yo'q* confirmation. Removal also takes the person out of the control group
(ban + unban, so they can be invited back later); this needs the bot's *Ban users* right
in the group, otherwise the owner is told to remove them by hand. The person is notified
about every change. Waiting requests are listed at the end with the same buttons.

**In the control group** every action checks the role of the person who did it, read from
the database each time, so a removed person loses access at once. Without a role: a button
press gets a "Ruxsat yo'q" pop-up; a reply to an appeal is **not** sent to the citizen and
the bot answers *⛔ Ruxsat yo'q. Botga /admin yuboring.* Messages sent anonymously "as the
group" cannot be tied to a person and are refused (*turn off anonymous mode*).

**Security.** Every panel and request button reads the presser's role (owner or super
admin) and the target's current role from the database again; a super admin pressing a
button for the super admin role, for another super admin or for the owner gets *Bu rolni
faqat bot egasi beradi va oladi*. Removal checks the target's role under the database
write lock, so a role the owner raised in the meantime is not removed. Callback data
carries only the action and the target user id. The owner is not stored in `roles` and cannot be changed or removed from inside
the bot. Every decision is written to `role_events` (never deleted) and to the log.

**Legacy mode.** With `OWNER_ID` empty the bot works as before access control (everyone in
the control group can act; `/masul` changes are for Telegram group admins) and logs one
WARNING at start. A non-numeric `OWNER_ID` stops the bot at start with a clear error.

Tables `roles`, `access_requests` and `role_events` are created on start
(`CREATE TABLE IF NOT EXISTS`), so existing databases upgrade with no data lost.

**Moving an existing bot to roles:** send `/id` to the bot in a private chat, set
`OWNER_ID`, restart; ask each current operator to send `/admin` and approve them one by
one (until then they cannot act in the group); give the bot the *Ban users* right in the
control group.

## Responsible persons and the weekly report

### Who is responsible for a region

Each of the 14 regions can have one responsible person (a Telegram account). Every new
appeal from that region is assigned to them automatically (`appeals.assigned_to`,
`assigned_at`). Only **super admins and the owner** can change assignments (see *Access
control*; in legacy mode without `OWNER_ID`: administrators of the control group).

| Command (in the control group) | What it does |
|---|---|
| `/masul` | Lists the 14 regions, their codes and current responsible persons. |
| `/masul` as a **Reply** to the person's message | Shows region buttons; tap the region. |
| `/masul qsh` as a Reply | Sets the person for that region at once. |
| `/masul qsh 123456789` | Sets by Telegram id (the person must be in the group for their name to show). |
| `/masul_ochir qsh` | Removes the region's responsible person. |

The region can be given by code (`qsh`, `sam`, ...) or by the start of its name
(`qashqadaryo`, `"toshkent sh"`). Bots can't be made responsible.

When a person is set for a region, the region's appeals that have nobody yet (old ones
too) go to them, and still-open appeals of the previous person move to them. Closed
appeals keep whoever handled them, so their rating stays theirs. After `/masul_ochir`,
new appeals of that region stay unassigned (listed separately in the report).

### Deadlines and colours

The deadline is `DEADLINE_DAYS` (default **15**) days after the appeal was received.
An appeal is closed when its status becomes *Hal qilindi* or *Rad etildi*
(`appeals.closed_at`; reopening clears it).

| Mark | Meaning |
|---|---|
| 🟢 | done on time: closed on or before the deadline |
| 🟡 | done late: closed after the deadline |
| 🔴 | not done: still open and the deadline has passed |
| ⏳ | in progress: still open and within the deadline, not scored yet |

**Closure score (0–100).** The earlier an appeal is closed before its deadline, the
higher its score:

| Appeal | Points |
|---|---|
| closed on time | 50 + 50 × (time left to the deadline ÷ the whole deadline): closed at once ≈ 100, halfway 75, on the last day 50 |
| closed late | 40 on the first day late, 5 less for each further day, never below 10 |
| open, deadline passed | 0 |
| open, within the deadline | not scored |

A republic, region, district or person's score is the average over its scored appeals,
rounded to a whole number ("—" when none is scored yet). Regions, districts and persons
are ranked by score, then fewer 🔴, then more appeals.
Each person also gets a bar of ten coloured squares (🟩🟨🟥⬜) in proportion to their
appeals, so the picture is visible at a glance.

### Extending the deadline (up to one month)

When the law allows extra checking, an operator presses *↗️ Muddatni uzaytirish* under the
appeal and confirms *✅ DD.MM.YYYY gacha uzaytirish*. The deadline becomes
`EXTENDED_DEADLINE_DAYS` (default **30**) days after receipt; the header shows
*⏰ Muddat: … (uzaytirilgan, name)* and the citizen is told the new date.

- once per appeal, only while it is open, and only **before** the usual 15-day deadline
  passes (a missed deadline cannot be hidden afterwards);
- an extended appeal is judged against its new deadline: closed by then is 🟢 and its
  score uses the whole 30 days; closed later is 🟡, still open after it is 🔴;
- extended appeals are also counted separately (↗️) in the report.

Write the reason for the extension as a `#note` reply under the appeal.

### Weekly report and `/hisobot`

Every Monday at `WEEKLY_REPORT_TIME` (default 09:00, in `TIMEZONE`) the bot posts to the
control group:

- the number of appeals received in the past week (Monday–Sunday, local time);
- regions ranked by closure score, each with 🟢/🟡/🔴/⏳ counts and its districts
  (score and counts for each);
- a list of districts with overdue, not-done appeals (🔴), most first;
- the responsible-person rating with 🟢/🟡/🔴/⏳ counts and score. The rating covers
  appeals received in the last `RATING_DAYS` (default 90) days, with colours as of the
  moment the report is made; persons with nothing rated yet and appeals with no
  responsible person are listed separately.

Long reports are split into several messages (Telegram's 4096-character limit). The bot
records which week it has sent, so a restart never posts it twice; if the bot was down at
report time and comes back within 12 hours, it sends the report then, otherwise that
week is skipped. `WEEKLY_REPORT_WEEKDAY` (0 = Monday) changes the day.

Any member of the control group can ask for a report:

- `/hisobot`: last 7 days up to now, rating over the last `RATING_DAYS` days;
- `/hisobot 01.11.2026 30.11.2026`: that period (both dates included, up to 366 days);
  the rating covers appeals received in the same period.

### Period reports in a private chat

The owner, super admins and report viewers send `/hisobot` to the bot in a private chat
and pick a period: *Bu hafta / O'tgan hafta*, *Bu oy / O'tgan oy*, *Bu yarim yil / O'tgan
yarim yil* (January–June, July–December), *Bu yil / O'tgan yil*. "Bu" is the current
period up to now, "O'tgan" the previous whole one, in local time. `/hisobot 01.01.2026
31.12.2026` gives any other period (up to 366 days). The report shows:

- the republic total, with resolved / rejected / still open counts, 🟢/🟡/🔴/⏳ and its score;
- every region ranked by score (regions with no appeals at the end) with count, share,
  🟢/🟡/🔴/⏳ and its districts with the same;
- the districts with overdue, not-done appeals;
- the responsible-person rating for appeals received in that period.

Under every private report there is a **📥 Excel faylini olish** button. It makes the
same report again (so it is up to date) and sends it as `hisobot_DD.MM.YYYY-DD.MM.YYYY.xlsx`
with four sheets:

| Sheet | Contents |
|---|---|
| Umumiy | republic total, resolved / rejected / still open, 🟢/🟡/🔴/⏳, extended count, republic score, how the score works, pie chart |
| Viloyatlar | every region ranked by score (zeros at the end): place, count, share, on time / late / overdue / in progress / extended, score, bar chart of scores |
| Tumanlar | every district with appeals ranked across the republic: place, count, shares, outcomes, score (filter on) |
| Reyting | responsible persons: place, outcomes, scored appeals, score; also people and regions with nothing scored |

The file holds counts and the names of responsible persons only, never citizens' data.
Names are written as plain text, so a name starting with `=` cannot run as a formula.
Needs `openpyxl` (in `requirements.txt`).

Access is checked on every button press, so a removed person loses it at once. In legacy
mode (no `OWNER_ID`) private reports are off.

An existing database is upgraded on start: `appeals` gets `due_at`, `extended_by` and
`extended_at` (extensions), the `roles` table is rebuilt to allow the `viewer` role (rows
kept), and before that `appeals` got `assigned_to`, `assigned_at`
and `closed_at` (already closed appeals get `closed_at` = their last status change), and
the tables `responsibles`, `staff` and `bot_settings` are created.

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
- Status buttons work only inside `ADMIN_GROUP_ID`, and only for people the owner gave
  a role (see *Access control*). Keep that group private.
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
`tests/test_stats.py` covers automatic assignment, the outcomes (🟢/🟡/🔴/⏳) and the
closure score at their boundaries, the weekly report contents and message splitting, the Monday trigger (sent
once, retried after a failure, skipped when stale), and the `/masul` and `/hisobot` commands.
`tests/test_extend_reports.py` covers deadline extension (confirmation, once only, refused
after the usual deadline or when closed, outcome and score against the new date), the colour
bars, calendar periods (including the new year), period reports with regions and districts
ranked by score, the report
viewer role, and access to private reports.
`tests/test_excel_report.py` covers the Excel file (sheets, every region ranked by score,
districts ranked across the republic with shares and scores, rating, charts, a formula-looking name kept as text, file names), the Excel button
under period and date-range reports, a forged over-long range, and access on every press.
`tests/test_access.py` covers scenarios 1–10 of the Access Control TZ (no-role button and
reply refused, request → approval, operator vs super admin on `/masul`, non-owner buttons,
removal with ban/unban, one request and the 24-hour wait, anonymous admins, legacy mode,
upgrading an existing database) plus role change, the owner panel and `/id`.
