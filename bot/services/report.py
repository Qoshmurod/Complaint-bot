"""Weekly statistics and the responsible-person rating.

Deadline colours (per appeal, as of the moment the report is made):
- green:  closed (resolved or rejected) on or before the deadline;
- yellow: closed, or still open, at most DEADLINE_GRACE_DAYS past the deadline;
- red:    closed, or still open, more than DEADLINE_GRACE_DAYS past the deadline;
- open:   still open and the deadline has not passed yet ("in progress", not rated).
The deadline is DEADLINE_DAYS after the appeal was received (to the minute).
"""
import asyncio
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

from aiogram import Bot

from bot import texts
from bot.config import Config
from bot.db import AppealRow, Database, utcnow
from bot.regions import REGIONS, region_code

log = logging.getLogger(__name__)

GREEN, YELLOW, RED, OPEN = "green", "yellow", "red", "open"
MESSAGE_LIMIT = 4096
# Key in bot_settings: local date of the last weekly report that was handled.
WEEKLY_KEY = "weekly_report_last"
# A report missed while the bot was down is still sent if the bot is back within this.
CATCH_UP = timedelta(hours=12)
CHECK_INTERVAL_SEC = 60


def deadline_colour(
    created_at: datetime,
    closed_at: datetime | None,
    now: datetime,
    deadline_days: int,
    grace_days: int,
) -> str:
    due = created_at + timedelta(days=deadline_days)
    if closed_at is None and now <= due:
        return OPEN
    late = (closed_at or now) - due
    if late <= timedelta(0):
        return GREEN
    if late <= timedelta(days=grace_days):
        return YELLOW
    return RED


@dataclass
class Score:
    region: str
    user_id: int | None
    name: str
    counts: Counter = field(default_factory=Counter)

    @property
    def rated(self) -> int:
        return self.counts[GREEN] + self.counts[YELLOW] + self.counts[RED]

    @property
    def percent(self) -> int | None:
        """Share of green among rated appeals, in whole percent."""
        if not self.rated:
            return None
        return round(100 * self.counts[GREEN] / self.rated)


@dataclass
class Report:
    title: str
    period: str
    rating_period: str
    total: int
    by_district: dict[str, Counter]  # region -> district -> count
    scores: list[Score]  # people with rated appeals, best first
    not_rated: list[Score]  # responsible people with nothing rated yet
    unassigned: list[Score]  # appeals of regions with nobody assigned
    made_at: str
    deadline_days: int
    grace_days: int


def _fmt(moment: datetime, tz: ZoneInfo, with_time: bool) -> str:
    local = moment.astimezone(tz)
    return local.strftime("%d.%m.%Y %H:%M" if with_time else "%d.%m.%Y")


def format_period(start: datetime, end: datetime, tz: ZoneInfo) -> str:
    """Whole days are shown as dates (end inclusive), anything else with times."""
    ls, le = start.astimezone(tz), end.astimezone(tz)
    if ls.time() == time(0) and le.time() == time(0):
        return f"{ls:%d.%m.%Y} – {le - timedelta(days=1):%d.%m.%Y}"
    return f"{_fmt(start, tz, True)} – {_fmt(end, tz, True)}"


async def build_report(
    db: Database,
    config: Config,
    *,
    title: str,
    start: datetime,
    end: datetime,
    rating_start: datetime,
    rating_end: datetime,
    now: datetime | None = None,
) -> Report:
    tz = ZoneInfo(config.timezone)
    now = now or utcnow()

    by_district: dict[str, Counter] = defaultdict(Counter)
    rows = await db.appeals_between(start, end)
    for row in rows:
        by_district[row.region][row.district] += 1

    responsibles = await db.list_responsibles()
    names = await db.staff_names()
    scores: dict[tuple[str, int | None], Score] = {}

    def score_for(region: str, user_id: int | None) -> Score:
        key = (region, user_id)
        if key not in scores:
            name = names.get(user_id, f"ID {user_id}") if user_id is not None else ""
            scores[key] = Score(region, user_id, name)
        return scores[key]

    rated_rows: list[AppealRow] = await db.appeals_between(rating_start, rating_end)
    for row in rated_rows:
        colour = deadline_colour(
            row.created_at, row.closed_at, now, config.deadline_days, config.deadline_grace_days
        )
        score_for(row.region, row.assigned_to).counts[colour] += 1
    # Every current responsible person is listed, even with no appeals.
    for code, resp in responsibles.items():
        score_for(REGIONS[code][0], resp.user_id)

    people = [s for s in scores.values() if s.user_id is not None]
    rated = sorted(
        (s for s in people if s.rated),
        key=lambda s: (-(s.percent or 0), s.counts[RED], -s.rated, s.region),
    )
    not_rated = sorted((s for s in people if not s.rated), key=lambda s: s.region)
    unassigned = sorted(
        (s for s in scores.values() if s.user_id is None),
        key=lambda s: (-sum(s.counts.values()), s.region),
    )
    return Report(
        title=title,
        period=format_period(start, end, tz),
        rating_period=format_period(rating_start, rating_end, tz),
        total=len(rows),
        by_district=dict(by_district),
        scores=rated,
        not_rated=not_rated,
        unassigned=unassigned,
        made_at=_fmt(now, tz, True),
        deadline_days=config.deadline_days,
        grace_days=config.deadline_grace_days,
    )


def _region_order(name: str) -> int:
    code = region_code(name)
    return list(REGIONS).index(code) if code else len(REGIONS)


def _counts(c: Counter) -> str:
    return texts.REPORT_COUNTS.format(
        green=c[GREEN], yellow=c[YELLOW], red=c[RED], open=c[OPEN]
    )


def render_report(report: Report) -> str:
    lines = [
        texts.REPORT_TITLE.format(title=report.title),
        texts.REPORT_PERIOD.format(period=report.period),
        "",
        texts.REPORT_TOTAL.format(total=report.total),
    ]
    if report.total:
        lines += ["", texts.REPORT_BY_REGION]
        regions = sorted(
            report.by_district.items(),
            key=lambda kv: (-sum(kv[1].values()), _region_order(kv[0])),
        )
        for region, districts in regions:
            lines.append(
                texts.REPORT_REGION_LINE.format(
                    region=escape(region), count=sum(districts.values())
                )
            )
            for district, count in sorted(districts.items(), key=lambda kv: (-kv[1], kv[0])):
                lines.append(
                    texts.REPORT_DISTRICT_LINE.format(district=escape(district), count=count)
                )

    lines += [
        "",
        texts.REPORT_RATING_TITLE,
        texts.REPORT_RATING_NOTE.format(
            period=report.rating_period,
            made_at=report.made_at,
            days=report.deadline_days,
            grace=report.grace_days,
        ),
        texts.REPORT_LEGEND.format(grace=report.grace_days),
    ]
    if not report.scores and not report.not_rated:
        lines.append(texts.REPORT_NO_RESPONSIBLES)
    for place, s in enumerate(report.scores, 1):
        lines.append(
            texts.REPORT_PERSON_LINE.format(
                place=place, name=escape(s.name), region=escape(s.region)
            )
        )
        lines.append(texts.REPORT_PERSON_SCORE.format(counts=_counts(s.counts), percent=s.percent))
    if report.not_rated:
        lines += ["", texts.REPORT_NOT_RATED]
        for s in report.not_rated:
            lines.append(
                texts.REPORT_NOT_RATED_LINE.format(
                    name=escape(s.name), region=escape(s.region), counts=_counts(s.counts)
                )
            )
    if report.unassigned:
        lines += ["", texts.REPORT_UNASSIGNED]
        for s in report.unassigned:
            lines.append(
                texts.REPORT_UNASSIGNED_LINE.format(
                    region=escape(s.region), counts=_counts(s.counts)
                )
            )
    return "\n".join(lines)


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def split_message(text: str, limit: int = MESSAGE_LIMIT) -> list[str]:
    """Split on line breaks so each part fits Telegram's limit.

    Every line of the report is self-contained HTML, so cutting between lines keeps
    tags balanced. A single over-long line (not expected) is cut hard.
    """
    parts: list[str] = []
    current: list[str] = []
    size = 0
    for line in text.split("\n"):
        while _utf16_len(line) > limit:
            head = line[: limit // 2]
            line = line[len(head):]
            if current:
                parts.append("\n".join(current))
                current, size = [], 0
            parts.append(head)
        extra = _utf16_len(line) + (1 if current else 0)
        if current and size + extra > limit:
            parts.append("\n".join(current))
            current, size = [], 0
            extra = _utf16_len(line)
        current.append(line)
        size += extra
    if current:
        parts.append("\n".join(current))
    return [p for p in parts if p.strip()] or [text[:limit]]


async def send_report(bot: Bot, chat_id: int, text: str, reply_to: int | None = None) -> None:
    for i, part in enumerate(split_message(text)):
        await bot.send_message(
            chat_id, part, reply_to_message_id=reply_to if i == 0 else None,
            disable_web_page_preview=True,
        )


# --- periods ------------------------------------------------------------------
def local_midnight(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time(0), tzinfo=tz).astimezone(timezone.utc)


def latest_trigger(now: datetime, config: Config) -> datetime:
    """The most recent weekly report moment (weekday + time, local) at or before `now`."""
    tz = ZoneInfo(config.timezone)
    local = now.astimezone(tz)
    hh, mm = (int(x) for x in config.weekly_report_time.split(":"))
    day = local.date() - timedelta(days=(local.weekday() - config.weekly_report_weekday) % 7)
    trigger = datetime.combine(day, time(hh, mm), tzinfo=tz)
    if trigger > local:
        trigger -= timedelta(days=7)
    return trigger.astimezone(timezone.utc)


def weekly_period(trigger: datetime, config: Config) -> tuple[datetime, datetime]:
    """The 7 whole local days before the trigger's day: Monday..Sunday for a Monday report."""
    tz = ZoneInfo(config.timezone)
    end = local_midnight(trigger.astimezone(tz).date(), tz)
    return end - timedelta(days=7), end


async def weekly_report_text(
    db: Database, config: Config, trigger: datetime, now: datetime | None = None
) -> str:
    start, end = weekly_period(trigger, config)
    report = await build_report(
        db, config,
        title=texts.REPORT_WEEKLY,
        start=start, end=end,
        rating_start=end - timedelta(days=config.rating_days), rating_end=end,
        now=now,
    )
    return render_report(report)


async def weekly_tick(bot: Bot, config: Config, db: Database, now: datetime | None = None) -> bool:
    """Send this week's report if it is due and was not handled yet. True if sent."""
    now = now or utcnow()
    trigger = latest_trigger(now, config)
    key = trigger.astimezone(ZoneInfo(config.timezone)).date().isoformat()
    if await db.get_setting(WEEKLY_KEY) == key:
        return False
    if now - trigger > CATCH_UP:
        # The bot was down (or just installed) long after the report time: skip this
        # week rather than post an old report days late.
        log.warning("Weekly report for %s skipped: bot was not running at report time", key)
        await db.set_setting(WEEKLY_KEY, key)
        return False
    text = await weekly_report_text(db, config, trigger, now)
    await send_report(bot, config.admin_group_id, text)
    await db.set_setting(WEEKLY_KEY, key)
    log.info("Weekly report for %s sent", key)
    return True


async def report_loop(bot: Bot, config: Config, db: Database) -> None:
    while True:
        try:
            await weekly_tick(bot, config, db)
        except Exception:
            # Not marked as handled: the next check tries again.
            log.exception("Weekly report failed; will try again")
        await asyncio.sleep(CHECK_INTERVAL_SEC)
