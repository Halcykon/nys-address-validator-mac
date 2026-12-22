"""The Excel results report: README, Dashboard, and Data sheets.

Sheet 1 "README" tells how to read the file and how to get the data as CSV.
Sheet 2 "Dashboard" shows what the run did to the original file: counts,
before/after, what the tool fixed, and what is still open, with charts.
Sheet 3 "Data" has all the rows (more sheets "Data 2", ... only if a file
has more rows than one Excel sheet can hold).

The workbook is written in openpyxl's write-only mode, so that 100,000+
rows use little memory and time. Every number on the Dashboard is a
COUNTIFS formula on the Data sheet (the owner's rule: no fixed numbers), so
the Dashboard follows edits on the Data sheet. Excel calculates them when it
opens the file. The columns of the Data sheet come from output.build_output().
"""
from __future__ import annotations

import io
import math
import re
from datetime import datetime

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.marker import DataPoint
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.properties import PageSetupProperties
from openpyxl.workbook.properties import CalcProperties

from . import output as O

EXCEL_MAX_ROWS = 1_048_576  # one header row + this - 1 data rows per sheet

# Colors (reference palette: blue for data, gray for "before", status colors
# only for the status words, always with the word itself).
BLUE = "257DE0"
GRAY = "9C9C9C"
INK = "191919"
INK_2 = "666666"
RULE = "D9D9D9"
TILE = "F3F6FA"
DECISION_FILL = {"1 OK TO MAIL": "DFF3E2", "2 CHECK BEFORE MAILING": "FEF0CC",
                 "3 DO NOT MAIL": "F9DCDC"}
# Bars for the 3 decisions: status colors (good / warning / critical), with labels.
DECISION_BAR = {"1 OK TO MAIL": "0AAC23", "2 CHECK BEFORE MAILING": "FBB315",
                "3 DO NOT MAIL": "DC3C3D"}

# Statuses, in the order of the Dashboard.
STATUS_ORDER = ["VALID", "FIXED", "REVIEW", "KEPT", "REJECTED", "HOUSE_NOT_FOUND",
                "PO_BOX", "OUT_OF_STATE",
                "NO_SUCH_STREET", "INCOMPLETE", "NOT_FOUND", "EMPTY"]

# Kinds of change in the reason text of a FIXED row, as Excel COUNTIFS
# wildcards (all must match). A row can have more than one.
FIX_KINDS_XL = [
    ("Street name spelling", ["*street '*", "<>*alias*"]),
    ("Street nickname changed to the official name", ["*alias*"]),
    ("ZIP code fixed", ["*ZIP ????? -> *"]),
    ("ZIP code added", ["*ZIP added*"]),
    ("City or town name", ["*city '*"]),
    ("House number", ["*house * -> *"]),
    ("Right address picked by a person", ["chosen by user*"]),
]

REVIEW_COL = "review_problem"  # internal name; on the Data sheet: val_problem_type


# Statuses of rows that are not correct after the run, in words.
NOT_FIXED_WORDS = [
    ("REVIEW", "A person must pick the right address"),
    ("HOUSE_NOT_FOUND", "Street found, but not this house number"),
    ("PO_BOX", "PO Box (not checked)"),
    ("NO_SUCH_STREET", "Street not found in this town or ZIP code"),
    ("INCOMPLETE", "Part of the address is missing"),
    ("NOT_FOUND", "Address not found"),
    ("REJECTED", "Rejected by a person"),
    ("EMPTY", "No address"),
]


# ---------------------------------------------------------------- numbers
def summarize(res: pd.DataFrame) -> dict:
    """Numbers that decide the layout (which rows the Dashboard lists).

    The Dashboard itself counts with formulas on the Data sheet.
    """
    status = res["status"].fillna("") if "status" in res else pd.Series("", index=res.index)
    counts = status.value_counts()
    others = [x for x in counts.index if x and x not in STATUS_ORDER]
    reason = res["reason"].fillna("").astype(str) if "reason" in res else pd.Series("", index=res.index)
    fixed = reason[status.eq("FIXED")]
    kinds = {name: int(_xl_match(fixed, pats).sum()) for name, pats in FIX_KINDS_XL}
    return {
        "kinds": kinds,
        "total": len(res),
        "counts": {x: int(counts.get(x, 0)) for x in STATUS_ORDER + others},
        "file_names": (sorted(res["source_file"].astype(str).unique())
                       if "source_file" in res else []),
    }


def _xl_match(text: pd.Series, patterns: list[str]) -> pd.Series:
    """The rows that match all Excel COUNTIFS wildcard patterns (* ? and <> for not)."""
    ok = pd.Series(True, index=text.index)
    for p in patterns:
        neg = p.startswith("<>")
        body = p[2:] if neg else p
        rx = "^" + "".join(".*" if ch == "*" else "." if ch == "?" else re.escape(ch)
                           for ch in body) + "$"
        hit = text.str.contains(rx, regex=True, flags=re.I | re.S)
        ok &= ~hit if neg else hit
    return ok


# ---------------------------------------------------------------- cell helpers
def _c(ws, value=None, *, bold=False, size=11, color=INK, fill=None, num=None,
       wrap=False, align=None, italic=False, border=False, underline=None):
    c = WriteOnlyCell(ws, value=value)
    c.font = Font(name="Calibri", bold=bold, size=size, color=color, italic=italic,
                  underline=underline)
    if fill:
        c.fill = PatternFill("solid", fgColor=fill)
    if num:
        c.number_format = num
    c.alignment = Alignment(wrap_text=wrap, horizontal=align, vertical="top")
    if border:
        c.border = Border(bottom=Side(style="thin", color=RULE))
    return c


def _link(ws, target: str, text: str, *, button=False):
    """A HYPERLINK formula: it works in write-only mode and in all Excel versions."""
    safe = text.replace('"', '""')
    c = _c(ws, f'=HYPERLINK("{target}","{safe}")', bold=button,
           color="FFFFFF" if button else BLUE, fill=BLUE if button else None,
           underline=None if button else "single", align="center" if button else None)
    return c


# ---------------------------------------------------------------- sheets
def _fit_page(ws, landscape: bool) -> None:
    """Print on one page wide."""
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_setup.orientation = "landscape" if landscape else "portrait"


def _readme(ws, s: dict, csv_name: str, data_sheets: list[str], made: str,
            groups: list[tuple[str, list[str]]]) -> None:
    """A short README for people who are not technical (the owner's rule)."""
    ws.sheet_view.showGridLines = False
    _fit_page(ws, False)
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions["B"].width = 28
    ws.column_dimensions["C"].width = 70
    blank = lambda: ws.append([])  # noqa: E731
    head = lambda text: ws.append([None, _c(ws, text, bold=True, size=13)])  # noqa: E731
    ws.append([None, _c(ws, "Address check results", bold=True, size=18)])
    ws.append([None, _c(ws, f"{s['total']:,} rows · {made}", color=INK_2)])
    blank()
    ws.append([None, _link(ws, "#'Dashboard'!A1", "Dashboard"), _c(ws, "The summary.")])
    ws.append([None, _link(ws, f"#'{data_sheets[0]}'!A1", "Data"), _c(ws, "All rows.")])
    blank()
    head("What to do with each row")
    for k, v in [(O.OK, "Mail it to the corrected address. Out-of-state addresses: mail as written."),
                 (O.CHECK, "Check it first. Pick the right address in the orange column."),
                 (O.NO, "Do not mail it. The address is wrong or missing.")]:
        ws.append([None, _c(ws, k, bold=True, fill=DECISION_FILL[k]), _c(ws, v)])
    ws.append([None, None, _c(ws, "The tool checks that the address exists in the official New York "
                                  "address lists. It does not check USPS delivery, missing apartment "
                                  "numbers, or moves.", italic=True, color=INK_2, wrap=True)])
    blank()
    head("Column colors")
    for name, _ in groups:
        ws.append([None, _c(ws, name, bold=True, color=INK if name == O.SRC else "FFFFFF",
                            fill=O.GROUP_COLOR[name]), _c(ws, O.GROUP_SHORT[name])])
    blank()
    head("Get the data as CSV")
    ws.row_dimensions[ws._max_row + 1].height = 22
    ws.append([None, _link(ws, csv_name, "Open the CSV file", button=True),
               _c(ws, "Works if the CSV is in the same folder as this file.", color=INK_2)])
    ws.append([None, _c(ws, "Or", color=INK_2),
               _c(ws, "Open the Data sheet. File > Save As > CSV UTF-8.", color=INK_2)])


def _bar(title: str, cats: Reference, vals: Reference, *, horizontal: bool, height: float,
         width: float = 15.5, colors: list[str] | None = None, percent=False) -> BarChart:
    ch = BarChart()
    ch.type = "bar" if horizontal else "col"
    ch.title = title
    ch.style = 2
    ch.legend = None
    ch.height, ch.width = height, width
    ch.gapWidth = 60
    ch.add_data(vals, titles_from_data=False)
    ch.set_categories(cats)
    ser = ch.series[0]
    ser.graphicalProperties = GraphicalProperties(solidFill=BLUE, ln=LineProperties(noFill=True))
    for i, col in enumerate(colors or []):
        pt = DataPoint(idx=i)
        pt.graphicalProperties = GraphicalProperties(solidFill=col, ln=LineProperties(noFill=True))
        ser.dPt.append(pt)
    ser.dLbls = DataLabelList()
    ser.dLbls.showVal = True
    for k in ("showSerName", "showCatName", "showLegendKey", "showPercent"):
        setattr(ser.dLbls, k, False)
    if percent:
        ser.dLbls.numFmt = "0.0%"
    ch.y_axis.delete = True          # the data labels give the values
    ch.y_axis.majorGridlines = None
    ch.x_axis.delete = False
    ch.x_axis.majorTickMark = "none"
    if horizontal:
        ch.x_axis.scaling.orientation = "maxMin"  # first row at the top
    if percent:
        ch.y_axis.scaling.min = 0
        ch.y_axis.scaling.max = 1
    return ch


class Counter:
    """Excel formulas that count rows on the Data sheet(s).

    Each formula is a COUNTIFS over whole columns of every data sheet, so the
    Dashboard follows the Data sheet: if you change a value there, the counts
    and the charts change too. Column names are the app's internal names; they
    are mapped to the names on the Data sheet.
    """

    def __init__(self, cols: list[str], sheets: list[str]):
        self.letter = {c: get_column_letter(i + 1) for i, c in enumerate(cols)}
        self.sheets = sheets

    def has(self, name: str) -> bool:
        return O.OUT_NAME.get(name, name) in self.letter

    def col(self, sheet: str, name: str) -> str:
        x = self.letter[O.OUT_NAME.get(name, name)]
        return f"'{sheet}'!${x}:${x}"

    def count(self, *conds: tuple[str, str]) -> str:
        """COUNTIFS(...) + ... for (column, criterion) pairs, without the "="."""
        parts = []
        for sh in self.sheets:
            args = ",".join(f'{self.col(sh, c)},"{crit}"' for c, crit in conds)
            parts.append(f"COUNTIFS({args})")
        return "+".join(parts)

    def rows(self) -> str:
        """All data rows: every row has a status (the header row does not count)."""
        return "+".join(f"(COUNTA({self.col(sh, 'status')})-1)" for sh in self.sheets)


def _dashboard(ws, s: dict, title_note: str, k: Counter, id_col: str | None = None) -> None:
    """The summary for people who are not technical: few numbers, plain words.

    Every number is a formula on the Data sheet. Table rows that are 0 at the
    time of the download are left out, so that the tables stay short.
    """
    ws.sheet_view.showGridLines = False
    _fit_page(ws, True)
    for col, v in {"A": 2, "B": 40, "C": 12, "D": 10, "E": 3}.items():
        ws.column_dimensions[col].width = v
    for col in range(6, 17):
        ws.column_dimensions[get_column_letter(col)].width = 11
    row = 0

    def put(cells, height=None):
        nonlocal row
        ws.append(cells)
        row += 1
        if height:
            ws.row_dimensions[row].height = height

    st = lambda v: k.count(("status", v))  # noqa: E731
    dec = lambda v: k.count((O.DECISION, v))  # noqa: E731
    put([None, _c(ws, "Summary", bold=True, size=18)], 30)
    put([None, _c(ws, title_note, color=INK_2)])
    put([])

    # Tiles: label / number / percent. Each tile: (first column, width in columns).
    spots = [(2, 1), (3, 2), (6, 2), (9, 2), (12, 2)]
    num_row = row + 2
    names = ["total", "ok", "check", "no", "fixed"]
    ref = {n: f"${get_column_letter(c)}${num_row}" for n, (c, _) in zip(names, spots)}
    T = ref["total"]
    tiles = [
        ("Addresses checked", k.rows(), None, INK),
        ("1 OK to mail", dec(O.OK), DECISION_FILL[O.OK], INK),
        ("2 Check before mailing", dec(O.CHECK), DECISION_FILL[O.CHECK], INK),
        ("3 Do not mail", dec(O.NO), DECISION_FILL[O.NO], INK),
        ("Fixed by the validator", st("FIXED"), None, BLUE),
    ]
    lines = [[None] * 13 for _ in range(3)]
    for (label, formula, fill, color), (start, w), name in zip(tiles, spots, names):
        fill = fill or TILE
        for ln in lines:
            for j in range(w):
                ln[start - 1 + j] = _c(ws, None, fill=fill)
        lines[0][start - 1] = _c(ws, label, color=INK_2, fill=fill)
        lines[1][start - 1] = _c(ws, "=" + formula, bold=True, size=22, fill=fill, num="#,##0",
                                 align="left", color=color)
        if name != "total":
            lines[2][start - 1] = _c(ws, f"=IF({T}=0,0,{ref[name]}/{T})", color=INK_2, fill=fill,
                                     num='0%" of all"', align="left")
    put(lines[0], 18)
    put(lines[1], 32)
    put(lines[2], 18)
    for start, w in spots:
        if w > 1:
            a, b = get_column_letter(start), get_column_letter(start + w - 1)
            for r in (row - 2, row - 1, row):
                ws.merged_cells.add(f"{a}{r}:{b}{r}")
    put([])

    before = st("VALID")
    P = lambda x: f'TEXT(IF({T}=0,0,{x}/{T}),"0%")'  # noqa: E731
    put([None, _c(ws, f'="Before: "&{P(before)}&" of the addresses were correct. Now: "&'
                      f'{P(ref["ok"])}&" are OK to mail."', bold=True, size=14)], 24)
    put([])

    def section(title: str, rows: list[tuple[str, str, str]], *, chart=None, note: str = "",
                fills: list[str] | None = None, header=("", "Rows", "Share")):
        """A small table in B:D (label, count formula, share formula) and its chart."""
        if not rows:
            return
        put([None, _c(ws, title, bold=True, size=13)], 20)
        if note:
            put([None, _c(ws, note, color=INK_2, italic=True)])
        top = row + 1
        put([None] + [_c(ws, h, bold=True, color=INK_2, border=True) for h in header])
        for i, (label, cnt, share) in enumerate(rows):
            r = row + 1
            put([None, _c(ws, label, border=True, fill=(fills or [None] * len(rows))[i]),
                 _c(ws, "=" + cnt, num="#,##0", border=True),
                 _c(ws, f"=IF({share}=0,0,C{r}/{share})", num="0%", border=True)])
        need = 0
        if chart is not None:
            ch = chart(top + 1, row)
            ws.add_chart(ch, f"F{top}")
            need = math.ceil(ch.height / 0.53) + 1  # a row is about 0.53 cm high
        for _ in range(max(0, need - (row - top + 1))):
            put([])
        put([])

    def rng(col: int, first: int, last: int) -> Reference:
        return Reference(ws, min_col=col, min_row=first, max_col=col, max_row=last)

    def hbar(title, colors=None):
        return lambda a, b: _bar(title, rng(2, a, b), rng(3, a, b), horizontal=True,
                                 height=max(4.5, 0.9 * (b - a + 1) + 2.5), colors=colors)

    # 1. Before and now.
    section("Correct addresses: before and now",
            [("Correct in your file", before, T), ("OK to mail now", ref["ok"], T)],
            chart=lambda a, b: _bar("Share of correct addresses", rng(2, a, b), rng(4, a, b),
                                    horizontal=False, height=7, colors=[GRAY, BLUE], percent=True))

    # 2. What to do.
    section("What to do with each address",
            [(x, ref[n], T) for x, n in zip(O.DECISIONS, ["ok", "check", "no"])],
            fills=[DECISION_FILL[x] for x in O.DECISIONS],
            chart=hbar("Rows by decision", colors=[DECISION_BAR[x] for x in O.DECISIONS]))

    # 3. What was fixed (only kinds that occur).
    fx = ref["fixed"]
    section("What the validator fixed",
            [(name, k.count(("status", "FIXED"), *[("reason", p) for p in pats]), fx)
             for name, pats in FIX_KINDS_XL if s["kinds"].get(name)],
            note="One address can have more than one fix.", header=("", "Rows", "Of fixed"),
            chart=hbar("Fixes"))

    # 4. Why some could not be fixed (only reasons that occur).
    section("Why some addresses were not fixed",
            [(w, st(x), T) for x, w in NOT_FIXED_WORDS if s["counts"].get(x)],
            chart=hbar("Not fixed, by reason"))

    # 5. Duplicates.
    dup = [("Rows whose address is also on another row",
            k.count((O.HOUSEHOLD[1], ">1")), T),
           ("Possible duplicates (same name, same address)",
            k.count((O.HOUSEHOLD[2], "YES")), T)]
    if id_col and k.has(O.ID_REPEAT):
        dup += [(f"Rows whose {id_col} is used more than once", k.count((O.ID_REPEAT, ">1")), T),
                (f"Rows with an empty {id_col}", k.count((O.ID_REPEAT, "0")), T)]
    section("Possible duplicates", dup, note="Nothing is removed. Check these before mailing.")

    # 6. By input file (only for more than one file).
    if len(s["file_names"]) > 1 and k.has("source_file"):
        put([None, _c(ws, "By file", bold=True, size=13)], 20)
        put([None] + [_c(ws, h, bold=True, color=INK_2, border=True) for h in
                      ["File", "Rows", "OK to mail", "", "Check", "Do not mail", "OK to mail %"]])
        for f in s["file_names"]:
            r = row + 1
            ff = f.replace('"', '""')
            fc = lambda *c: k.count(("source_file", ff), *c)  # noqa: E731
            put([None, _c(ws, f, border=True),
                 _c(ws, "=" + fc(), num="#,##0", border=True),
                 _c(ws, "=" + fc((O.DECISION, O.OK)), num="#,##0", border=True),
                 _c(ws, None, border=True),
                 _c(ws, "=" + fc((O.DECISION, O.CHECK)), num="#,##0", border=True),
                 _c(ws, "=" + fc((O.DECISION, O.NO)), num="#,##0", border=True),
                 _c(ws, f"=IF(C{r}=0,0,D{r}/C{r})", num="0%", border=True)])
    put([])
    put([None, _c(ws, "The numbers count the rows on the Data sheet. If you change the Data "
                      "sheet, they change too.", color=INK_2, italic=True)])


def _data_sheets(wb, data: pd.DataFrame, groups: dict[str, str], headers: dict | None = None) -> list:
    per = EXCEL_MAX_ROWS - 1
    n_sheets = max(1, math.ceil(len(data) / per))
    cols = [str(c) for c in data.columns]
    L = {c: get_column_letter(i + 1) for i, c in enumerate(cols)}
    widths = {O.DECISION: 24, O.ORIGINAL: 42, O.CORRECTED: 42, O.WHAT_COL: 30, O.DETAILS: 45,
              O.PICK: 42, "val_street_line": 28, "val_city": 16, "val_zip": 8, "val_state": 8,
              O.HOUSEHOLD[0]: 14, O.HOUSEHOLD[1]: 12, O.HOUSEHOLD[2]: 12}
    sheets = []
    for s_i in range(n_sheets):
        ws = wb.create_sheet("Data" if s_i == 0 else f"Data {s_i + 1}")
        sheets.append(ws.title)
        ws.freeze_panes = "B2"
        ws.sheet_properties.outlinePr.summaryRight = False  # the +/- button sits left of a group
        ws.column_dimensions.max_outline = 2  # openpyxl writes the sheet format before the columns
        for i, c in enumerate(cols, 1):
            ws.column_dimensions[get_column_letter(i)].width = widths.get(
                c, 34 if c in O.MATCHES else max(10, min(len(c) + 2, 24)))
        # Groups that fold with the +/- buttons above the header: the technical
        # and source columns (level 1), and the source columns on their own (level 2).
        for c in cols:
            if groups[c] in (O.TECHG, O.SRC):
                ws.column_dimensions[L[c]].outline_level = 1 if groups[c] == O.TECHG else 2
        part = data.iloc[s_i * per:(s_i + 1) * per]
        last = len(part) + 1
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{last}"
        dcol = L[O.DECISION]
        for val, color in DECISION_FILL.items():
            ws.conditional_formatting.add(
                f"{dcol}2:{dcol}{last}", CellIsRule(operator="equal", formula=[f'"{val}"'],
                                                    fill=PatternFill("solid", bgColor=color)))
        # The dropdown: a list from the 3 match cells of the same row.
        if last > 1:
            dv = DataValidation(type="list", formula1=f"${L[O.MATCHES[0]]}2:${L[O.MATCHES[-1]]}2",
                                allow_blank=True, showErrorMessage=False, showInputMessage=True,
                                promptTitle="Pick a match",
                                prompt="Pick the correct address from the list.")
            dv.add(f"{L[O.PICK]}2:{L[O.PICK]}{last}")
            ws.data_validations.append(dv)
        head = []
        for c in cols:
            cell = WriteOnlyCell(ws, value=(headers or {}).get(c, c))
            g = groups[c]
            cell.font = Font(bold=True, color=INK if g == O.SRC else "FFFFFF")
            cell.fill = PatternFill("solid", fgColor=O.GROUP_COLOR[g])
            head.append(cell)
        ws.append(head)
        # Plain values: fast. NaN -> empty cell. Text that starts with "=" stays text.
        obj = part.astype(object).where(part.notna(), None)
        for values in obj.itertuples(index=False, name=None):
            ws.append([_text(ws, v) if isinstance(v, str) and v.startswith("=") else v
                       for v in values])
    return sheets


def _text(ws, v: str) -> WriteOnlyCell:
    """A cell that keeps "=..." as text, so that input data never becomes a formula."""
    c = WriteOnlyCell(ws, value=v)
    c.data_type = "s"
    return c


def output_table(res: pd.DataFrame, *, id_col: str | None = None, name_col: str | None = None,
                 first: list[str] | None = None, near: list[str] | None = None,
                 now: datetime | None = None, layout: list[dict] | None = None) -> pd.DataFrame:
    """The table of the CSV and the Data sheet (the same columns).

    layout: the user's column order and header names (output.apply_layout).
    """
    out = O.build_output(res, id_col=id_col, name_col=name_col, first=first, near=near,
                         run_date=(now or datetime.now()).strftime("%Y-%m-%d"))
    return O.apply_layout(out, layout)


def build_report(res: pd.DataFrame, *, run_seconds: float | None = None,
                 reference: str = "", csv_name: str = "validated_addresses.csv",
                 id_col: str | None = None, name_col: str | None = None,
                 first: list[str] | None = None, near: list[str] | None = None,
                 now: datetime | None = None, layout: list[dict] | None = None) -> bytes:
    """The Excel report as bytes (README, Dashboard, Data).

    res is the app's result table (internal column names). The other
    arguments go to output.build_output().
    """
    now = now or datetime.now()
    made = now.strftime("%Y-%m-%d %H:%M")
    s = summarize(res)
    files = s["file_names"]
    note = []
    if files:
        note.append("File: " + ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else ""))
    note.append(f"{s['total']:,} rows")
    if run_seconds is not None:
        note.append(f"run time {run_seconds / 60:.1f} min" if run_seconds >= 90 else f"run time {run_seconds:.0f} s")
    if reference:
        note.append(f"reference data: {reference}")
    note.append(f"made on {made}")

    data = output_table(res, id_col=id_col, name_col=name_col, first=first, near=near, now=now)
    # The user's order. The formulas, colors and widths use the output names; only
    # the header row of the Data sheet shows the user's names.
    data = data[O.layout_order([str(c) for c in data.columns], layout)]
    cols = [str(c) for c in data.columns]
    headers = O.layout_headers([d for d in layout or [] if d.get("col") in set(cols)])
    first_ok = [c for c in (first or []) if c in cols]
    near_ok = [c for c in (near or []) if c in cols]
    groups = O.column_groups(cols, first_ok, near_ok)
    legend = [(g, [c for c in cols if groups[c] == g]) for g in O.GROUP_COLOR]
    legend = [(g, cs) for g, cs in legend if cs]

    wb = Workbook(write_only=True)
    # Excel calculates the Dashboard formulas when it opens the file.
    wb.calculation = CalcProperties(fullCalcOnLoad=True)
    ws1 = wb.create_sheet("README")
    ws2 = wb.create_sheet("Dashboard")
    data_titles = [("Data" if k == 0 else f"Data {k + 1}")
                   for k in range(max(1, math.ceil(len(data) / (EXCEL_MAX_ROWS - 1))))]
    _readme(ws1, s, csv_name, data_titles, made, legend)
    _dashboard(ws2, s, " · ".join(note), Counter(cols, data_titles), id_col)
    _data_sheets(wb, data, groups, headers)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
