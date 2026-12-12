"""Statistics, the closure score and the ratings (responsible persons, regions, districts).

Outcome of one appeal (as of the moment the report is made):
- green:  closed (resolved or rejected) on or before its deadline;
- yellow: closed after its deadline;
- red:    still open and its deadline has passed (not done);
- open:   still open and its deadline has not passed yet (in progress, not scored).
The deadline is DEADLINE_DAYS after the appeal was received (to the minute), or the
extended deadline when an operator extended it (extra checking allowed by law, up to
EXTENDED_DEADLINE_DAYS after receipt). Extended appeals are also counted separately (↗️).

Closure score of one appeal, 0-100 (see `appeal_points`):
- closed on time: 50 + 50 x (time left to the deadline / whole deadline), so closing at
  once gives about 100 and closing on the last minute gives 50;
- closed late: 40, minus 5 for every started day late, at least 10;
- open and overdue: 0;
- open within the deadline: not scored.
A person's, district's, region's or the republic's score is the average over its scored
appeals. Ratings are sorted by score, then by fewer overdue open appeals.

Period reports (week / month / half-year / year, current or previous) add the republic
total, status counts and every region with its share; see `period_bounds`.

A report can be limited to some regions (`regions`): a regional responsible person gets
only their own region(s) in a private chat. Appeals, districts and the rating then hold
nothing from other regions, and totals and shares are those of the region(s).
"""
import asyncio
import logging
import math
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
OUTCOMES = (GREEN, YELLOW, RED, OPEN)
EXTENDED = "extended"  # counted next to the outcomes, not instead of them
BAR_CELLS = 10
BAR_SQUARES = {GREEN: "🟩", YELLOW: "🟨", RED: "🟥", OPEN: "⬜"}
# Closure score (see the module docstring).
ON_TIME_MIN = 50  # closed exactly at the deadline
LATE_START = 40  # closed up to one day late
LATE_STEP = 5  # minus this for every further started day late
LATE_MIN = 10
MESSAGE_LIMIT = 4096
# Key in bot_settings: local date of the last weekly report that was handled.
WEEKLY_KEY = "weekly_report_last"
# A report missed while the bot was down is still sent if the bot is back within this.
CATCH_UP = timedelta(hours=12)
CHECK_INTERVAL_SEC = 60


def _due(created_at: datetime, deadline_days: int, due_at: datetime | None) -> datetime:
    return due_at or created_at + timedelta(days=deadline_days)


def deadline_colour(
    created_at: datetime,
    closed_at: datetime | None,
    now: datetime,
    deadline_days: int,
    due_at: datetime | None = None,
) -> str:
    """Outcome of one appeal. `due_at` is the extended deadline, if any."""
    due = _due(created_at, deadline_days, due_at)
    if closed_at is None:
        return OPEN if now <= due else RED
    return GREEN if closed_at <= due else YELLOW


def appeal_points(
    created_at: datetime,
    closed_at: datetime | None,
    now: datetime,
    deadline_days: int,
    due_at: datetime | None = None,
) -> float | None:
    """Closure score of one appeal, 0-100; None while it is open within the deadline."""
    due = _due(created_at, deadline_days, due_at)
    if closed_at is None:
        return None if now <= due else 0.0
    if closed_at <= due:
        whole = (due - created_at).total_seconds()
        left = max((due - closed_at).total_seconds(), 0.0)
        return ON_TIME_MIN + (100 - ON_TIME_MIN) * min(left / whole, 1.0) if whole > 0 else 100.0
    days_late = math.ceil((closed_at - due).total_seconds() / 86400)
    return float(max(LATE_MIN, LATE_START - LATE_STEP * (days_late - 1)))


@dataclass
class Tally:
    """Outcome counts and the closure score of a group of appeals."""
    counts: Counter = field(default_factory=Counter)
    points: float = 0.0
    scored: int = 0

    def add(self, outcome: str, points: float | None, extended: bool) -> None:
        self.counts[outcome] += 1
        if extended:
            self.counts[EXTENDED] += 1
        if points is not None:
            self.points += points
            self.scored += 1

    @property
    def total(self) -> int:
        return _total(self.counts)

    @property
    def score(self) -> int | None:
        """Average closure score, 0-100; None when nothing is scored yet."""
        if not self.scored:
            return None
        return int(self.points / self.scored + 0.5)


def rank_key(tally: Tally, name: str = "") -> tuple:
    """Best first: higher score, fewer overdue open, more appeals; unscored last."""
    return (
        tally.score is None, -(tally.score or 0), tally.counts[RED], -tally.total,
        _region_order(name), name,
    )


@dataclass
class Score:
    region: str
    user_id: int | None
    name: str
    tally: Tally = field(default_factory=Tally)

    @property
    def counts(self) -> Counter:
        return self.tally.counts

    @property
    def rated(self) -> int:
        return self.tally.scored

    @property
    def score(self) -> int | None:
        return self.tally.score


@dataclass
class Report:
    title: str
    period: str
    rating_period: str
    total: int
    by_district: dict[str, Counter]  # region -> district -> count
    scores: list[Score]  # people with scored appeals, best first
    not_rated: list[Score]  # responsible people with nothing scored yet
    unassigned: list[Score]  # appeals of regions with nobody assigned
    made_at: str
    deadline_days: int
    extended_days: int = 30
    # Period reports only: every region (zeros too) with its share, and status counts.
    full: bool = False
    statuses: Counter = field(default_factory=Counter)
    # Outcomes and scores of the appeals received in the period.
    republic: Tally = field(default_factory=Tally)
    regions: dict[str, Tally] = field(default_factory=dict)
    districts: dict[tuple[str, str], Tally] = field(default_factory=dict)
    # Bounds of the report period in UTC (used for the Excel file name).
    start: datetime | None = None
    end: datetime | None = None
    # Region names the report is limited to; empty = the whole republic.
    scope: tuple[str, ...] = ()

    @property
    def area(self) -> str:
        """What the totals cover: "Respublika" or the region name(s)."""
        return ", ".join(self.scope) if self.scope else "Respublika"

    def known_regions(self) -> list[str]:
        """Regions a full report lists, zeros too: every region, or those of the scope."""
        if self.scope:
            return list(self.scope)
        return [name for name, _ in REGIONS.values()]

    @property
    def colours(self) -> Counter:
        return self.republic.counts

    def ranked_regions(self) -> list[str]:
        """Regions with appeals in the period, best first."""
        return sorted(self.regions, key=lambda r: rank_key(self.regions[r], r))

    def ranked_districts(self, region: str | None = None) -> list[tuple[str, str]]:
        keys = [k for k in self.districts if region is None or k[0] == region]
        return sorted(keys, key=lambda k: rank_key(self.districts[k], k[0]) + (k[1],))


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
    regions: tuple[str, ...] | None = None,
) -> Report:
    """Report of appeals received in [start, end); the rating covers [rating_start, rating_end).

    With `regions`, only appeals and responsible persons of those regions are counted.
    """
    tz = ZoneInfo(config.timezone)
    now = now or utcnow()
    scope = tuple(regions or ())

    def wanted(region: str) -> bool:
        return not scope or region in scope

    def judge(row: AppealRow) -> tuple[str, float | None, bool]:
        args = (row.created_at, row.closed_at, now, config.deadline_days, row.due_at)
        return deadline_colour(*args), appeal_points(*args), row.due_at is not None

    by_district: dict[str, Counter] = defaultdict(Counter)
    statuses: Counter = Counter()
    republic = Tally()
    regions: dict[str, Tally] = defaultdict(Tally)
    districts: dict[tuple[str, str], Tally] = defaultdict(Tally)
    rows = [r for r in await db.appeals_between(start, end) if wanted(r.region)]
    for row in rows:
        by_district[row.region][row.district] += 1
        statuses[row.status] += 1
        verdict = judge(row)
        republic.add(*verdict)
        regions[row.region].add(*verdict)
        districts[(row.region, row.district)].add(*verdict)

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
        if wanted(row.region):
            score_for(row.region, row.assigned_to).tally.add(*judge(row))
    # Every current responsible person is listed, even with no appeals.
    for code, resp in responsibles.items():
        if wanted(REGIONS[code][0]):
            score_for(REGIONS[code][0], resp.user_id)

    people = [s for s in scores.values() if s.user_id is not None]
    rated = sorted((s for s in people if s.rated), key=lambda s: rank_key(s.tally, s.region))
    not_rated = sorted((s for s in people if not s.rated), key=lambda s: s.region)
    unassigned = sorted(
        (s for s in scores.values() if s.user_id is None),
        key=lambda s: (-_total(s.counts), s.region),
    )
    if scope:
        title = texts.REPORT_SCOPE_TITLE.format(title=title, regions=", ".join(scope))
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
        extended_days=config.extended_deadline_days,
        full=full,
        statuses=statuses,
        republic=republic,
        regions=dict(regions),
        districts=dict(districts),
        start=start,
        end=end,
        scope=scope,
    )


def _total(c: Counter) -> int:
    """Appeals in an outcome counter (the extended count is on top, not an outcome)."""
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


def _score(tally: Tally) -> str:
    return "—" if tally.score is None else str(tally.score)


def colour_bar(c: Counter, cells: int = BAR_CELLS) -> str:
    """A row of coloured squares in proportion to the outcomes (largest remainder).

    Every outcome that has at least one appeal gets at least one square.
    """
    order = list(OUTCOMES)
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


def _regions_lines(report: Report) -> list[str]:
    """Regions and districts ranked by score, with their outcomes (who did the work)."""
    lines = ["", texts.REPORT_BY_REGION_RATING]
    for place, region in enumerate(report.ranked_regions(), 1):
        tally = report.regions[region]
        share = (
            texts.REPORT_REGION_SHARE_PART.format(share=_share(tally.total, report.total))
            if report.full else ""
        )
        lines.append(texts.REPORT_REGION_RANK.format(
            place=place, region=escape(region), count=tally.total, share=share,
            score=_score(tally),
        ))
        lines.append(texts.REPORT_UNIT_COUNTS.format(counts=_counts(tally.counts)))
        for key in report.ranked_districts(region):
            d = report.districts[key]
            lines.append(texts.REPORT_DISTRICT_RANK.format(
                district=escape(key[1]), count=d.total, score=_score(d),
                counts=_counts(d.counts),
            ))
    if report.full:
        known = report.known_regions()
        for region in sorted((r for r in known if r not in report.regions), key=_region_order):
            lines.append(texts.REPORT_REGION_EMPTY.format(region=escape(region)))
    overdue = [(key, d.counts[RED]) for key, d in report.districts.items() if d.counts[RED]]
    if overdue:
        lines += ["", texts.REPORT_OVERDUE_TITLE]
        for (region, district), n in sorted(overdue, key=lambda kv: (-kv[1], kv[0])):
            lines.append(texts.REPORT_OVERDUE_LINE.format(
                region=escape(region), district=escape(district), count=n,
            ))
    return lines


def render_report(report: Report) -> str:
    lines = [
        texts.REPORT_TITLE.format(title=report.title),
        texts.REPORT_PERIOD.format(period=report.period),
        "",
    ]
    if report.full:
        open_count = report.total - report.statuses["resolved"] - report.statuses["rejected"]
        total_line = (
            texts.REPORT_SCOPE_TOTAL.format(regions=escape(report.area), total=report.total)
            if report.scope else texts.REPORT_REPUBLIC.format(total=report.total)
        )
        lines += [
            total_line,
            texts.REPORT_STATUS_LINE.format(
                resolved=report.statuses["resolved"], rejected=report.statuses["rejected"],
                open=open_count,
            ),
            texts.REPORT_DEADLINE_LINE.format(
                counts=_counts(report.republic.counts), score=_score(report.republic)
            ),
        ]
        if report.total:
            lines.append(texts.REPORT_PERSON_BAR.format(bar=colour_bar(report.colours)).strip())
    else:
        lines.append(texts.REPORT_TOTAL.format(total=report.total))
    if report.total or report.full:
        lines += _regions_lines(report)

    lines += [
        "",
        texts.REPORT_RATING_TITLE,
        texts.REPORT_RATING_NOTE.format(
            period=report.rating_period,
            made_at=report.made_at,
            days=report.deadline_days,
        ),
        texts.REPORT_LEGEND.format(extended=report.extended_days),
        texts.REPORT_SCORE_NOTE,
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
        lines.append(texts.REPORT_PERSON_SCORE.format(counts=_counts(s.counts), score=s.score))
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
    db: Database, config: Config, period: str, previous: bool, now: datetime | None = None,
    regions: tuple[str, ...] | None = None,
) -> Report:
    """Full report of a calendar period; the rating covers the same period."""
    now = now or utcnow()
    start, end = period_bounds(period, previous, now, config)
    return await build_report(
        db, config, title=texts.REPORT_PERIOD_TITLES[period], start=start, end=end,
        rating_start=start, rating_end=end, now=now, full=True, regions=regions,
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
