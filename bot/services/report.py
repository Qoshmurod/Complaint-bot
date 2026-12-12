"""Weekly statistics and the responsible-person rating.

Deadline colours (per appeal, as of the moment the report is made):
- green:  closed (resolved or rejected) on or before the deadline;
- yellow: closed, or still open, at most DEADLINE_GRACE_DAYS past the deadline;
- red:    closed, or still open, more than DEADLINE_GRACE_DAYS past the deadline;
- open:   still open and the deadline has not passed yet ("in progress", not rated).
The deadline is DEADLINE_DAYS after the appeal was received (to the minute), or the
extended deadline when an operator extended it (extra checking allowed by law, up to
EXTENDED_DEADLINE_DAYS after receipt). An extended appeal closed by its extended deadline
is green; extended appeals are also counted separately (↗️).

Period reports (week / month / half-year / year, current or previous) add the republic
total, status counts and every region with its share; see `period_bounds`.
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
EXTENDED = "extended"  # counted next to the colours, not instead of them
BAR_CELLS = 10
BAR_SQUARES = {GREEN: "🟩", YELLOW: "🟨", RED: "🟥", OPEN: "⬜"}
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
    due_at: datetime | None = None,
) -> str:
    """Colour of one appeal. `due_at` is the extended deadline, if any."""
    due = due_at or created_at + timedelta(days=deadline_days)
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
    extended_days: int = 30
    # Period reports only: every region (zeros too) with its share, statuses, colours.
    full: bool = False
    statuses: Counter = field(default_factory=Counter)
    colours: Counter = field(default_factory=Counter)
    region_colours: dict[str, Counter] = field(default_factory=dict)  # region -> colours
    # Bounds of the report period in UTC (used for the Excel file name).
    start: datetime | None = None
    end: datetime | None = None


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
    full: bool = False,
) -> Report:
    tz = ZoneInfo(config.timezone)
    now = now or utcnow()

    def colour_of(row: AppealRow) -> str:
        return deadline_colour(
            row.created_at, row.closed_at, now, config.deadline_days,
            config.deadline_grace_days, row.due_at,
        )

    by_district: dict[str, Counter] = defaultdict(Counter)
    statuses: Counter = Counter()
    colours: Counter = Counter()
    region_colours: dict[str, Counter] = defaultdict(Counter)
    rows = await db.appeals_between(start, end)
    for row in rows:
        by_district[row.region][row.district] += 1
        statuses[row.status] += 1
        colour = colour_of(row)
        colours[colour] += 1
        region_colours[row.region][colour] += 1
        if row.due_at is not None:
            colours[EXTENDED] += 1
            region_colours[row.region][EXTENDED] += 1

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
        score = score_for(row.region, row.assigned_to)
        score.counts[colour_of(row)] += 1
        if row.due_at is not None:
            score.counts[EXTENDED] += 1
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
        key=lambda s: (-_total(s.counts), s.region),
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
        extended_days=config.extended_deadline_days,
        full=full,
        statuses=statuses,
        colours=colours,
        region_colours=dict(region_colours),
        start=start,
        end=end,
    )


def _total(c: Counter) -> int:
    """Appeals in a colour counter (the extended count is on top, not a colour)."""
    return c[GREEN] + c[YELLOW] + c[RED] + c[OPEN]


def _region_order(name: str) -> int:
    code = region_code(name)
    return list(REGIONS).index(code) if code else len(REGIONS)


def _counts(c: Counter) -> str:
    text = texts.REPORT_COUNTS.format(
        green=c[GREEN], yellow=c[YELLOW], red=c[RED], open=c[OPEN]
    )
    if c[EXTENDED]:
        text += texts.REPORT_COUNTS_EXTENDED.format(extended=c[EXTENDED])
    return text


def colour_bar(c: Counter, cells: int = BAR_CELLS) -> str:
    """A row of coloured squares in proportion to the colours (largest remainder).

    Every colour that has at least one appeal gets at least one square.
    """
    order = [GREEN, YELLOW, RED, OPEN]
    total = _total(c)
    if not total:
        return ""
    exact = {k: cells * c[k] / total for k in order}
    sizes = {k: int(exact[k]) for k in order}
    left = cells - sum(sizes.values())
    for k in sorted(order, key=lambda k: exact[k] - sizes[k], reverse=True)[:left]:
        sizes[k] += 1
    for k in order:
        if c[k] and not sizes[k]:
            biggest = max(order, key=lambda x: sizes[x])
            sizes[biggest] -= 1
            sizes[k] = 1
    return "".join(BAR_SQUARES[k] * sizes[k] for k in order)


def _share(count: int, total: int) -> str:
    if not total:
        return "0"
    value = 100 * count / total
    return f"{value:.1f}".rstrip("0").rstrip(".") if value < 10 else str(round(value))


def _all_regions_lines(report: Report) -> list[str]:
    lines = ["", texts.REPORT_BY_REGION_ALL]
    known = [name for name, _ in REGIONS.values()]
    extra = [r for r in report.by_district if r not in known]  # regions renamed later
    names = sorted(
        known + extra,
        key=lambda r: (-sum(report.by_district.get(r, Counter()).values()), _region_order(r)),
    )
    for region in names:
        districts = report.by_district.get(region, Counter())
        count = sum(districts.values())
        if not count:
            lines.append(texts.REPORT_REGION_EMPTY.format(region=escape(region)))
            continue
        lines.append(
            texts.REPORT_REGION_SHARE.format(
                region=escape(region), count=count, share=_share(count, report.total)
            )
        )
        for district, n in sorted(districts.items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(texts.REPORT_DISTRICT_LINE.format(district=escape(district), count=n))
    return lines


def render_report(report: Report) -> str:
    lines = [
        texts.REPORT_TITLE.format(title=report.title),
        texts.REPORT_PERIOD.format(period=report.period),
        "",
    ]
    if report.full:
        open_count = report.total - report.statuses["resolved"] - report.statuses["rejected"]
        lines += [
            texts.REPORT_REPUBLIC.format(total=report.total),
            texts.REPORT_STATUS_LINE.format(
                resolved=report.statuses["resolved"], rejected=report.statuses["rejected"],
                open=open_count,
            ),
            texts.REPORT_DEADLINE_LINE.format(counts=_counts(report.colours)),
        ]
        if report.total:
            lines.append(texts.REPORT_PERSON_BAR.format(bar=colour_bar(report.colours)).strip())
        lines += _all_regions_lines(report)
    else:
        lines.append(texts.REPORT_TOTAL.format(total=report.total))
    if report.total and not report.full:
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
        texts.REPORT_LEGEND.format(grace=report.grace_days, extended=report.extended_days),
    ]
    if not report.scores and not report.not_rated:
        lines.append(texts.REPORT_NO_RESPONSIBLES)
    for place, s in enumerate(report.scores, 1):
        lines.append(
            texts.REPORT_PERSON_LINE.format(
                place=place, name=escape(s.name), region=escape(s.region)
            )
        )
        lines.append(texts.REPORT_PERSON_BAR.format(bar=colour_bar(s.counts)))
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


async def send_report(
    bot: Bot, chat_id: int, text: str, reply_to: int | None = None, reply_markup=None
) -> None:
    """Send a report in parts; `reply_markup` goes under the last part."""
    parts = split_message(text)
    for i, part in enumerate(parts):
        await bot.send_message(
            chat_id, part, reply_to_message_id=reply_to if i == 0 else None,
            disable_web_page_preview=True,
            reply_markup=reply_markup if i == len(parts) - 1 else None,
        )


# --- periods ------------------------------------------------------------------
def local_midnight(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time(0), tzinfo=tz).astimezone(timezone.utc)


def _month_start(day: date, back: int = 0) -> date:
    """First day of the month `back` months before the month of `day`."""
    index = day.year * 12 + day.month - 1 - back
    return date(index // 12, index % 12 + 1, 1)


def period_bounds(
    period: str, previous: bool, now: datetime, config: Config
) -> tuple[datetime, datetime]:
    """[start, end) in UTC of a calendar period in local time.

    period: "w" week (Monday..Sunday), "m" month, "h" half-year (Jan-Jun / Jul-Dec),
    "y" year. previous=False: the current period up to now; True: the previous whole one.
    """
    tz = ZoneInfo(config.timezone)
    today = now.astimezone(tz).date()
    if period == "w":
        first = today - timedelta(days=today.weekday())
        prev_first = first - timedelta(days=7)
    elif period == "m":
        first = _month_start(today)
        prev_first = _month_start(today, 1)
    elif period == "h":
        first = date(today.year, 1 if today.month <= 6 else 7, 1)
        prev_first = date(today.year - 1, 7, 1) if first.month == 1 else date(today.year, 1, 1)
    elif period == "y":
        first = date(today.year, 1, 1)
        prev_first = date(today.year - 1, 1, 1)
    else:
        raise ValueError(f"Unknown period: {period}")
    if previous:
        return local_midnight(prev_first, tz), local_midnight(first, tz)
    # Up to now; +1 s takes in this very second (the end is exclusive).
    return local_midnight(first, tz), now + timedelta(seconds=1)


async def period_report(
    db: Database, config: Config, period: str, previous: bool, now: datetime | None = None
) -> Report:
    """Full report of a calendar period; the rating covers the same period."""
    now = now or utcnow()
    start, end = period_bounds(period, previous, now, config)
    return await build_report(
        db, config, title=texts.REPORT_PERIOD_TITLES[period], start=start, end=end,
        rating_start=start, rating_end=end, now=now, full=True,
    )


async def period_report_text(
    db: Database, config: Config, period: str, previous: bool, now: datetime | None = None
) -> str:
    return render_report(await period_report(db, config, period, previous, now))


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
