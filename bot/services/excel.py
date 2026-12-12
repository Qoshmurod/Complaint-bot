"""Excel (.xlsx) version of a period report.

The workbook holds only counts and the names of responsible persons, never the
citizens' data. Sheets:
- Umumiy:    republic total, statuses, deadline colours and a pie chart;
- Viloyatlar: every region (zeros too) with its share, colours and a bar chart;
- Tumanlar:  every district with appeals, its share in the region and the republic;
- Reyting:   the responsible-person rating with colour counts and the score.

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

from bot.regions import REGIONS
from bot.services.report import (
    EXTENDED,
    GREEN,
    OPEN,
    RED,
    YELLOW,
    Report,
    _region_order,
    _total,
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


def _colour_cells(c: Counter) -> list:
    return [
        (c[GREEN], {"fill": FILLS[GREEN]}),
        (c[YELLOW], {"fill": FILLS[YELLOW]}),
        (c[RED], {"fill": FILLS[RED]}),
        (c[OPEN], {"fill": FILLS[OPEN]}),
        c[EXTENDED],
    ]


def _colour_headers(grace: int) -> list[str]:
    return [
        "Muddatida",
        f"Kechikkan (≤{grace} kun)",
        f"Kechikkan (>{grace} kun)",
        "Muddati tugamagan",
        "Uzaytirilgan",
    ]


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
        ["Respublika bo'yicha jami murojaatlar", (report.total, {"bold": True})],
        ["Hal qilindi", s["resolved"]],
        ["Rad etildi", s["rejected"]],
        ["Ko'rib chiqilmoqda", open_count],
    ]
    row = _table(ws, row, ["Ko'rsatkich", "Soni"], rows, widths=[44, 14])
    row += 1
    colour_start = row + 1
    headers = _colour_headers(report.grace_days)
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
    ]
    for note in notes:
        _put(ws, row, 1, note).alignment = Alignment(wrap_text=True)
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        ws.row_dimensions[row].height = 45
        row += 1
    if _total(c):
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


def _region_names(report: Report) -> list[str]:
    known = [name for name, _ in REGIONS.values()]
    extra = [r for r in report.by_district if r not in known]  # regions renamed later
    return sorted(
        known + extra,
        key=lambda r: (-sum(report.by_district.get(r, Counter()).values()), _region_order(r)),
    )


def _regions(ws: Worksheet, report: Report) -> None:
    row = _heading(ws, report, "Viloyatlar")
    first = row + 1
    rows = []
    for i, region in enumerate(_region_names(report), 1):
        count = sum(report.by_district.get(region, Counter()).values())
        colours = report.region_colours.get(region, Counter())
        rows.append(
            [i, region, count, (_ratio(count, report.total), {"fmt": PERCENT})]
            + _colour_cells(colours)
        )
    rows.append(
        ["", ("Respublika bo'yicha", {"bold": True}), (report.total, {"bold": True}),
         (1.0 if report.total else 0.0, {"fmt": PERCENT, "bold": True})]
        + _colour_cells(report.colours)
    )
    headers = ["№", "Viloyat", "Murojaatlar", "Ulushi"] + _colour_headers(report.grace_days)
    _table(ws, row, headers, rows, widths=[5, 34, 13, 10, 12, 15, 15, 15, 13])
    ws.freeze_panes = ws.cell(row=first, column=3)
    if report.total:
        last = first + len(rows) - 2  # without the total row
        chart = BarChart()
        chart.type = "bar"
        chart.title = "Viloyatlar kesimida murojaatlar"
        chart.legend = None
        chart.add_data(Reference(ws, min_col=3, min_row=row, max_row=last), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=2, min_row=first, max_row=last))
        chart.series[0].graphicalProperties.solidFill = "1F4E78"
        chart.y_axis.majorGridlines = None
        chart.y_axis.number_format = "0"
        chart.x_axis.tickLblSkip = 1  # a name for every region
        chart.x_axis.delete = False
        chart.y_axis.delete = False
        chart.x_axis.scaling.orientation = "maxMin"  # biggest region on top
        chart.height, chart.width = 14, 18
        ws.add_chart(chart, f"B{first + len(rows) + 2}")


def _districts(ws: Worksheet, report: Report) -> None:
    row = _heading(ws, report, "Tumanlar")
    rows = []
    for region in _region_names(report):
        districts = report.by_district.get(region)
        if not districts:
            continue
        in_region = sum(districts.values())
        for district, n in sorted(districts.items(), key=lambda kv: (-kv[1], kv[0])):
            rows.append([
                region, district, n,
                (_ratio(n, in_region), {"fmt": PERCENT}),
                (_ratio(n, report.total), {"fmt": PERCENT}),
            ])
    if not rows:
        _put(ws, row, 1, "Bu davrda murojaat kelmagan")
        return
    headers = ["Viloyat", "Tuman / shahar", "Murojaatlar", "Viloyatdagi ulushi", "Respublikadagi ulushi"]
    _table(ws, row, headers, rows, widths=[30, 30, 13, 14, 16])
    ws.auto_filter.ref = f"A{row}:E{row + len(rows)}"
    ws.freeze_panes = ws.cell(row=row + 1, column=1)


def _rating(ws: Worksheet, report: Report) -> None:
    row = _heading(ws, report, "Reyting")
    _put(ws, 4, 1, f"Reyting davri: {report.rating_period}; natija = muddatida yopilganlar ulushi")
    headers = (
        ["O'rin", "Mas'ul", "Viloyat"] + _colour_headers(report.grace_days)
        + ["Baholangan", "Natija"]
    )
    rows = []
    for place, s in enumerate(report.scores, 1):
        percent = s.percent or 0
        fill = FILLS[GREEN] if percent >= 80 else FILLS[YELLOW] if percent >= 50 else FILLS[RED]
        rows.append(
            [place, s.name, s.region] + _colour_cells(s.counts)
            + [s.rated, (percent / 100, {"fmt": "0%", "fill": fill, "bold": True})]
        )
    for s in report.not_rated:
        rows.append(["—", s.name, s.region] + _colour_cells(s.counts) + [0, "baholanmagan"])
    for s in report.unassigned:
        rows.append(
            ["—", "Mas'ul belgilanmagan", s.region] + _colour_cells(s.counts) + [s.rated, "—"]
        )
    if not rows:
        _put(ws, row, 1, "Mas'ullar belgilanmagan")
        return
    _table(ws, row, headers, rows, widths=[7, 30, 28, 12, 15, 15, 15, 13, 12, 10])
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
