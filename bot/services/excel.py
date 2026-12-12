"""Excel (.xlsx) version of a period report.

The workbook holds only counts and the names of responsible persons, never the
citizens' data. Sheets:
- Umumiy:    republic total, statuses, outcomes, the republic score and a pie chart;
- Viloyatlar: regions ranked by the closure score, with outcomes and shares (zeros too)
              and a bar chart of the scores;
- Tumanlar:  every district with appeals, ranked across the republic by score, with
              outcomes and its share in the region and the republic;
- Reyting:   the responsible-person rating with outcome counts and the score.
Outcomes and the score are explained in bot.services.report.
A report limited to some regions (a regional responsible person's) lists only those
regions; "Respublika" in totals and shares is then replaced by the region name(s).

Text that comes from people (names) is always written as a plain string, so a name
that starts with "=" cannot become a formula when the file is opened.
"""
from collections import Counter
from datetime import datetime, time, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.chart import BarChart, PieChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.series import DataPoint
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from bot.services.report import (
    EXTENDED,
    GREEN,
    OPEN,
    RED,
    YELLOW,
    Report,
    Tally,
    _region_order,
)

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

FILLS = {
    GREEN: PatternFill("solid", fgColor="C6EFCE"),
    YELLOW: PatternFill("solid", fgColor="FFEB9C"),
    RED: PatternFill("solid", fgColor="FFC7CE"),
    OPEN: PatternFill("solid", fgColor="E7E6E6"),
}
CHART_COLOURS = {GREEN: "63BE7B", YELLOW: "FFD966", RED: "F8696B", OPEN: "BFBFBF"}
HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TOTAL_FONT = Font(bold=True)
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
PERCENT = "0.0%"


def _clean(value: str) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", value)


def _put(ws: Worksheet, row: int, col: int, value, *, bold=False, fill=None, fmt=None):
    """Write one cell; strings are always stored as text, never as formulas."""
    if isinstance(value, str):
        value = _clean(value)
    cell = ws.cell(row=row, column=col, value=value)
    if isinstance(value, str):
        cell.data_type = "s"
    if bold:
        cell.font = TOTAL_FONT
    if fill is not None:
        cell.fill = fill
    if fmt:
        cell.number_format = fmt
    return cell


def _table(ws: Worksheet, row: int, headers: list[str], rows: list[list], widths=None) -> int:
    """Header + rows with borders; returns the next free row."""
    for col, title in enumerate(headers, 1):
        cell = _put(ws, row, col, title)
        cell.font, cell.fill = HEADER_FONT, HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    for r, values in enumerate(rows, row + 1):
        for col, value in enumerate(values, 1):
            if isinstance(value, tuple):  # (value, options)
                value, opts = value
            else:
                opts = {}
            _put(ws, r, col, value, **opts).border = BORDER
    if widths:
        for col, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(col)].width = width
    return row + len(rows) + 1


def _ratio(count: int, total: int) -> float:
    return count / total if total else 0.0


OUTCOME_LABELS = {
    GREEN: "Muddatida yopilgan",
    YELLOW: "Kechikib yopilgan",
    RED: "Muddati o'tgan, yopilmagan",
    OPEN: "Muddati bor (ishlanmoqda)",
}
SCORE_NOTE = (
    "Ball (0–100): muddatida yopilsa 50–100, qancha erta yopilsa shuncha yuqori (darhol "
    "≈100, oxirgi kuni 50); kechikib yopilsa 40, har keyingi kechikkan kun uchun −5, "
    "kamida 10; muddati o'tib yopilmagan bo'lsa 0. Muddati bor murojaatlar baholanmaydi. "
    "Ball — baholangan murojaatlar o'rtachasi."
)


def _colour_cells(c: Counter) -> list:
    return [
        (c[GREEN], {"fill": FILLS[GREEN]}),
        (c[YELLOW], {"fill": FILLS[YELLOW]}),
        (c[RED], {"fill": FILLS[RED]}),
        (c[OPEN], {"fill": FILLS[OPEN]}),
        c[EXTENDED],
    ]


def _colour_headers() -> list[str]:
    return [OUTCOME_LABELS[k] for k in (GREEN, YELLOW, RED, OPEN)] + ["Uzaytirilgan"]


def _score_fill(score: int) -> PatternFill:
    return FILLS[GREEN] if score >= 80 else FILLS[YELLOW] if score >= 50 else FILLS[RED]


def _score_cell(tally: Tally):
    """The score as a whole number with a traffic-light fill; "—" when not scored."""
    if tally.score is None:
        return "—"
    return (tally.score, {"fill": _score_fill(tally.score), "bold": True})


def _heading(ws: Worksheet, report: Report, sheet_title: str) -> int:
    ws.title = sheet_title
    # Printing: landscape, all columns on one page width.
    ws.page_setup.orientation = "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    _put(ws, 1, 1, report.title).font = Font(bold=True, size=14)
    _put(ws, 2, 1, f"Davr: {report.period}")
    _put(ws, 3, 1, f"Holat: {report.made_at} bo'yicha")
    return 5


def _summary(ws: Worksheet, report: Report) -> None:
    row = _heading(ws, report, "Umumiy")
    s, c = report.statuses, report.colours
    open_count = report.total - s["resolved"] - s["rejected"]
    rows = [
        [f"{report.area} bo'yicha jami murojaatlar", (report.total, {"bold": True})],
        ["Hal qilindi", s["resolved"]],
        ["Rad etildi", s["rejected"]],
        ["Ko'rib chiqilmoqda", open_count],
        [f"{report.area} balli (0–100)", _score_cell(report.republic)],
    ]
    row = _table(ws, row, ["Ko'rsatkich", "Soni"], rows, widths=[44, 14])
    row += 1
    colour_start = row + 1
    headers = _colour_headers()
    rows = [
        [headers[0], (c[GREEN], {"fill": FILLS[GREEN]})],
        [headers[1], (c[YELLOW], {"fill": FILLS[YELLOW]})],
        [headers[2], (c[RED], {"fill": FILLS[RED]})],
        [headers[3], (c[OPEN], {"fill": FILLS[OPEN]})],
    ]
    row = _table(ws, row, ["Muddat bo'yicha", "Soni"], rows)
    _put(ws, row, 1, headers[4])
    _put(ws, row, 2, c[EXTENDED])
    row += 2
    notes = [
        f"Muddat: murojaat kelganidan {report.deadline_days} kun. Qonun qo'shimcha o'rganishga "
        f"ruxsat bersa, {report.extended_days} kungacha uzaytiriladi; yangi muddatgacha "
        "yopilgani muddatida hisoblanadi.",
        "Uzaytirilganlar ranglar ichida ham hisoblangan, alohida soni qo'shimcha ko'rsatilgan.",
        SCORE_NOTE,
    ]
    for note in notes:
        _put(ws, row, 1, note).alignment = Alignment(wrap_text=True)
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        ws.row_dimensions[row].height = 45
        row += 1
    if report.republic.total:
        pie = PieChart()
        pie.title = "Muddat bo'yicha"
        pie.add_data(Reference(ws, min_col=2, min_row=colour_start, max_row=colour_start + 3))
        pie.set_categories(Reference(ws, min_col=1, min_row=colour_start, max_row=colour_start + 3))
        for i, key in enumerate((GREEN, YELLOW, RED, OPEN)):
            point = DataPoint(idx=i)
            point.graphicalProperties.solidFill = CHART_COLOURS[key]
            pie.series[0].dPt.append(point)
        pie.dataLabels = DataLabelList()
        pie.dataLabels.showPercent = True
        for name in ("showVal", "showCatName", "showSerName", "showLeaderLines", "showLegendKey"):
            setattr(pie.dataLabels, name, False)
        pie.height, pie.width = 8, 12
        ws.add_chart(pie, "D5")


def _regions(ws: Worksheet, report: Report) -> None:
    row = _heading(ws, report, "Viloyatlar")
    first = row + 1
    rows = []
    ranked = report.ranked_regions()
    for place, region in enumerate(ranked, 1):
        tally = report.regions[region]
        rows.append(
            [place, region, tally.total, (_ratio(tally.total, report.total), {"fmt": PERCENT})]
            + _colour_cells(tally.counts) + [_score_cell(tally)]
        )
    known = report.known_regions()
    for region in sorted((r for r in known if r not in report.regions), key=_region_order):
        rows.append(["—", region, 0, (0.0, {"fmt": PERCENT})] + _colour_cells(Counter()) + ["—"])
    rows.append(
        ["", ("Jami" if report.scope else "Respublika bo'yicha", {"bold": True}),
         (report.total, {"bold": True}),
         (1.0 if report.total else 0.0, {"fmt": PERCENT, "bold": True})]
        + _colour_cells(report.republic.counts) + [_score_cell(report.republic)]
    )
    headers = ["O'rin", "Viloyat", "Murojaatlar", "Ulushi"] + _colour_headers() + ["Ball"]
    _table(ws, row, headers, rows, widths=[7, 34, 13, 10, 13, 13, 15, 15, 13, 9])
    ws.freeze_panes = ws.cell(row=first, column=3)
    _put(ws, first + len(rows) + 1, 1, SCORE_NOTE).alignment = Alignment(
        wrap_text=True, vertical="top"
    )
    ws.merge_cells(start_row=first + len(rows) + 1, start_column=1,
                   end_row=first + len(rows) + 1, end_column=10)
    ws.row_dimensions[first + len(rows) + 1].height = 48
    scored = [r for r in ranked if report.regions[r].score is not None]
    if scored:
        last = first + len(scored) - 1  # scored regions come first
        score_col = len(headers)
        chart = BarChart()
        chart.type = "bar"
        chart.title = "Viloyatlar balli (0–100)"
        chart.legend = None
        chart.add_data(
            Reference(ws, min_col=score_col, min_row=row, max_row=last), titles_from_data=True
        )
        chart.set_categories(Reference(ws, min_col=2, min_row=first, max_row=last))
        chart.series[0].graphicalProperties.solidFill = "1F4E78"
        chart.y_axis.majorGridlines = None
        chart.y_axis.number_format = "0"
        chart.y_axis.scaling.min = 0
        chart.y_axis.scaling.max = 100
        chart.x_axis.tickLblSkip = 1  # a name for every region
        chart.x_axis.delete = False
        chart.y_axis.delete = False
        chart.x_axis.scaling.orientation = "maxMin"  # best region on top
        chart.height, chart.width = min(14, 3 + 0.9 * len(scored)), 18  # cm, fits the bars
        ws.add_chart(chart, f"B{first + len(rows) + 3}")


def _districts(ws: Worksheet, report: Report) -> None:
    row = _heading(ws, report, "Tumanlar")
    rows = []
    for place, (region, district) in enumerate(report.ranked_districts(), 1):
        tally = report.districts[(region, district)]
        in_region = report.regions[region].total
        rows.append(
            [place, region, district, tally.total,
             (_ratio(tally.total, in_region), {"fmt": PERCENT}),
             (_ratio(tally.total, report.total), {"fmt": PERCENT})]
            + _colour_cells(tally.counts) + [_score_cell(tally)]
        )
    if not rows:
        _put(ws, row, 1, "Bu davrda murojaat kelmagan")
        return
    headers = (
        ["O'rin", "Viloyat", "Tuman / shahar", "Murojaatlar", "Viloyatdagi ulushi",
         "Jami ichidagi ulushi" if report.scope else "Respublikadagi ulushi"]
        + _colour_headers() + ["Ball"]
    )
    _table(ws, row, headers, rows, widths=[7, 28, 28, 13, 12, 14, 13, 13, 15, 15, 13, 9])
    ws.auto_filter.ref = f"A{row}:{get_column_letter(len(headers))}{row + len(rows)}"
    ws.freeze_panes = ws.cell(row=row + 1, column=4)


def _rating(ws: Worksheet, report: Report) -> None:
    row = _heading(ws, report, "Reyting")
    _put(ws, 4, 1, f"Reyting davri: {report.rating_period}; ball 0–100 (izoh Umumiy varag'ida)")
    headers = ["O'rin", "Mas'ul", "Viloyat"] + _colour_headers() + ["Baholangan", "Ball"]
    rows = []
    for place, s in enumerate(report.scores, 1):
        rows.append(
            [place, s.name, s.region] + _colour_cells(s.counts) + [s.rated, _score_cell(s.tally)]
        )
    for s in report.not_rated:
        rows.append(["—", s.name, s.region] + _colour_cells(s.counts) + [0, "baholanmagan"])
    for s in report.unassigned:
        rows.append(
            ["—", "Mas'ul belgilanmagan", s.region] + _colour_cells(s.counts)
            + [s.rated, _score_cell(s.tally)]
        )
    if not rows:
        _put(ws, row, 1, "Mas'ullar belgilanmagan")
        return
    _table(ws, row, headers, rows, widths=[7, 30, 28, 13, 13, 15, 15, 13, 12, 9])
    ws.freeze_panes = ws.cell(row=row + 1, column=3)


def build_workbook(report: Report) -> bytes:
    wb = Workbook()
    _summary(wb.active, report)
    _regions(wb.create_sheet(), report)
    _districts(wb.create_sheet(), report)
    _rating(wb.create_sheet(), report)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def file_name(report: Report, tz: ZoneInfo) -> str:
    """hisobot_DD.MM.YYYY-DD.MM.YYYY.xlsx (last day inclusive)."""
    if report.start is None or report.end is None:
        return "hisobot.xlsx"
    start, end = report.start.astimezone(tz), report.end.astimezone(tz)
    last = end - timedelta(days=1) if end.time() == time(0) else end
    return f"hisobot_{start:%d.%m.%Y}-{last:%d.%m.%Y}.xlsx"


def period_code(start: datetime, end: datetime, tz: ZoneInfo) -> tuple[str, str]:
    """Local first and last day as YYYYMMDD, for a date-range Excel button."""
    s, e = start.astimezone(tz), end.astimezone(tz) - timedelta(days=1)
    return f"{s:%Y%m%d}", f"{e:%Y%m%d}"
