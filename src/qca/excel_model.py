"""Excel comp-plan model with live formulas.

A sales-ops or finance user can change the plan inputs (yellow cells) and every payout,
quota and total recalculates in Excel. A 'Check' column compares each Excel formula with
the Python engine's value for the default inputs, so the two cannot silently drift apart.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName

from qca import comp
from qca.config import ASSUMPTIONS

INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
HEAD_FILL = PatternFill("solid", fgColor="1F3A5F")
HEAD_FONT = Font(bold=True, color="FFFFFF")
BOLD = Font(bold=True)
USD = '"$"#,##0'
PCT = "0.0%"
MULT = '0.00"x"'

PLAN = comp.PLANS["capped"]  # the workbook's default inputs reproduce the recommended plan

# Named input cells on the "Plan inputs" sheet.
INPUTS = [
    ("AnnualOTI", "Annual on-target incentive per rep (USD)", ASSUMPTIONS.annual_oti, USD),
    ("Threshold", "Threshold: no payout below this attainment", PLAN.threshold, PCT),
    ("Tier1End", "Tier 1 ends at attainment", PLAN.tiers[0].end, PCT),
    ("Rate1", "Tier 1 rate (payout per unit of attainment)", PLAN.tiers[0].rate, MULT),
    ("Tier2End", "Tier 2 (accelerator) ends at attainment", PLAN.tiers[1].end, PCT),
    ("Rate2", "Tier 2 rate (accelerator)", PLAN.tiers[1].rate, MULT),
    ("Rate3", "Tier 3 rate (above Tier 2)", PLAN.tiers[2].rate, MULT),
    ("Cap", "Payout cap (multiple of OTI)", PLAN.cap, MULT),
    ("Stretch", "Team target stretch over last quarter's bookings", ASSUMPTIONS.quota_stretch, PCT),
]


def payout_formula(att_cell: str) -> str:
    return (f"=IF({att_cell}<Threshold,0,MIN(Cap,Rate1*MIN({att_cell},Tier1End)"
            f"+Rate2*MAX(0,MIN({att_cell},Tier2End)-Tier1End)+Rate3*MAX(0,{att_cell}-Tier2End)))")


def _header(ws, row: int, headers: list[str]) -> None:
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row=row, column=j, value=h)
        c.fill, c.font = HEAD_FILL, HEAD_FONT
        c.alignment = Alignment(wrap_text=True, vertical="center")


def _widths(ws, widths: list[int]) -> None:
    for j, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(j)].width = w


def write(path: Path, quota_plan: pd.DataFrame, paid: pd.DataFrame) -> None:
    wb = Workbook()

    # ---- README
    ws = wb.active
    ws.title = "README"
    lines = [
        ("Sales comp plan model", BOLD),
        ("Yellow cells on 'Plan inputs' are editable; everything else is a formula.", None),
        ("Default inputs reproduce the recommended plan: " + PLAN.name + ".", None),
        ("'Backtest' replays Q3-Q4 2017 with historical-share quotas: change a rate and see what it would have cost.", None),
        ("'Quotas 2018-Q1' splits next quarter's team target by each rep's share of the last two quarters' bookings.", None),
        ("'Check' columns compare Excel with the Python engine for the default inputs; they show OK unless inputs change.", None),
        ("Source data: Maven Analytics 'CRM Sales Opportunities' (public). OTI and stretch are assumptions, not data.", None),
    ]
    for i, (text, font) in enumerate(lines, start=1):
        c = ws.cell(row=i, column=1, value=text)
        if font:
            c.font = Font(bold=True, size=14)
    ws.column_dimensions["A"].width = 110

    # ---- Plan inputs (named cells)
    wi = wb.create_sheet("Plan inputs")
    _header(wi, 1, ["Input", "Value"])
    for i, (name, label, value, fmt) in enumerate(INPUTS, start=2):
        wi.cell(row=i, column=1, value=label)
        c = wi.cell(row=i, column=2, value=value)
        c.fill, c.number_format = INPUT_FILL, fmt
        wb.defined_names[name] = DefinedName(name, attr_text=f"'Plan inputs'!$B${i}")
    r = len(INPUTS) + 3
    wi.cell(row=r, column=1, value="Quarterly OTI per rep").font = BOLD
    wi.cell(row=r, column=2, value="=AnnualOTI/4").number_format = USD
    wb.defined_names["QuarterOTI"] = DefinedName("QuarterOTI", attr_text=f"'Plan inputs'!$B${r}")
    _widths(wi, [52, 14])

    # Payout curve table + chart
    wi.cell(row=r + 2, column=1, value="Attainment").font = BOLD
    wi.cell(row=r + 2, column=2, value="Payout (x OTI)").font = BOLD
    start = r + 3
    for k, a in enumerate([x / 10 for x in range(0, 26)]):
        row = start + k
        wi.cell(row=row, column=1, value=a).number_format = PCT
        wi.cell(row=row, column=2, value=payout_formula(f"A{row}")).number_format = MULT
    chart = LineChart()
    chart.title = "Payout curve"
    chart.y_axis.title = "Payout (x OTI)"
    chart.x_axis.title = "Quota attainment"
    chart.add_data(Reference(wi, min_col=2, min_row=start - 1, max_row=start + 25), titles_from_data=True)
    chart.set_categories(Reference(wi, min_col=1, min_row=start, max_row=start + 25))
    chart.height, chart.width = 8, 16
    wi.add_chart(chart, "D2")

    # ---- Backtest sheet
    wbk = wb.create_sheet("Backtest")
    hist = paid[paid["method"] == "history"].sort_values(["quarter", "rep"]).reset_index(drop=True)
    headers = ["Quarter", "Rep", "Region", "Quota", "Actual bookings", "Attainment",
               "Payout (x OTI)", "Payout ($)", "Python payout ($)", "Check"]
    _header(wbk, 1, headers)
    for i, rrow in hist.iterrows():
        x = i + 2
        wbk.cell(row=x, column=1, value=rrow["quarter"])
        wbk.cell(row=x, column=2, value=rrow["rep"])
        wbk.cell(row=x, column=3, value=rrow["region"])
        wbk.cell(row=x, column=4, value=round(float(rrow["quota"]), 2)).number_format = USD
        wbk.cell(row=x, column=5, value=float(rrow["actual"])).number_format = USD
        wbk.cell(row=x, column=6, value=f"=E{x}/D{x}").number_format = PCT
        wbk.cell(row=x, column=7, value=payout_formula(f"F{x}")).number_format = MULT
        wbk.cell(row=x, column=8, value=f"=G{x}*QuarterOTI").number_format = USD
        wbk.cell(row=x, column=9, value=round(float(rrow["payout_capped"]), 2)).number_format = USD
        wbk.cell(row=x, column=10, value=f'=IF(ABS(H{x}-I{x})<1,"OK","DIFF")')
    last = len(hist) + 1
    wbk.conditional_formatting.add(f"J2:J{last}", CellIsRule(operator="equal", formula=['"DIFF"'],
                                                              fill=PatternFill("solid", fgColor="F4CCCC")))
    s = last + 2
    summary = [
        ("Total bookings", f"=SUM(E2:E{last})", USD),
        ("Total incentive paid", f"=SUM(H2:H{last})", USD),
        ("Cost of sales (incentive / bookings)", f"=B{s + 1}/B{s}", PCT),
        ("Incentive budget (OTI x rep-quarters)", f"=QuarterOTI*COUNTA(B2:B{last})", USD),
        ("Paid vs budget", f"=B{s + 1}/B{s + 3}", PCT),
        ("Reps paid nothing (below threshold)", f"=COUNTIF(G2:G{last},0)", "0"),
        ("Payouts at the cap", f"=COUNTIF(G2:G{last},Cap)", "0"),
        ("Rows where Excel differs from Python", f'=COUNTIF(J2:J{last},"DIFF")', "0"),
    ]
    for k, (label, f, fmt) in enumerate(summary):
        wbk.cell(row=s + k, column=1, value=label).font = BOLD
        c = wbk.cell(row=s + k, column=2, value=f)
        c.number_format = fmt
    wbk.freeze_panes = "A2"
    _widths(wbk, [36, 20, 10, 12, 15, 12, 14, 12, 16, 8])

    # ---- Quotas for next quarter
    wq = wb.create_sheet("Quotas 2018-Q1")
    _header(wq, 1, ["Rep", "Region", "Manager", "Q4 2017 bookings", "Q3+Q4 2017 bookings",
                    "Share of team", "Quota", "Python quota", "Check"])
    qp = quota_plan.sort_values("rep").reset_index(drop=True)
    n = len(qp)
    last = n + 1
    for i, rrow in qp.iterrows():
        x = i + 2
        wq.cell(row=x, column=1, value=rrow["rep"])
        wq.cell(row=x, column=2, value=rrow["region"])
        wq.cell(row=x, column=3, value=rrow["manager"])
        wq.cell(row=x, column=4, value=float(rrow["prev_q_bookings"])).number_format = USD
        wq.cell(row=x, column=5, value=float(rrow["trailing_2q_bookings"])).number_format = USD
        wq.cell(row=x, column=6, value=f"=E{x}/SUM($E$2:$E${last})").number_format = PCT
        wq.cell(row=x, column=7, value=f"=TeamTarget*F{x}").number_format = USD
        wq.cell(row=x, column=8, value=round(float(rrow["quota"]), 2)).number_format = USD
        wq.cell(row=x, column=9, value=f'=IF(ABS(G{x}-H{x})<1,"OK","DIFF")')
    t = last + 2
    wq.cell(row=t, column=1, value="Team target = Q4 bookings x (1 + stretch)").font = BOLD
    wq.cell(row=t, column=7, value=f"=SUM(D2:D{last})*(1+Stretch)").number_format = USD
    wb.defined_names["TeamTarget"] = DefinedName("TeamTarget", attr_text=f"'Quotas 2018-Q1'!$G${t}")
    wq.freeze_panes = "A2"
    _widths(wq, [20, 10, 18, 16, 18, 12, 14, 14, 8])

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
