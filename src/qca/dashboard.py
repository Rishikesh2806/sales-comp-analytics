"""Self-contained HTML dashboard (Plotly, no server, works offline).

Light and dark themes are both built from the same data with their own palette steps;
the page picks one from the viewer's OS setting and can be toggled. Every chart has a
table view underneath, so no value is only reachable by hovering.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from qca import comp, quota

THEMES = {
    "light": {
        "surface": "#ffffff", "page": "#f9f9f9", "ink": "#191919", "ink2": "#666666",
        "grid": "#e7e7e7", "axis": "#c2c2c2", "muted": "#c2c2c2",
        "s1": "#257de0", "s2": "#f47230", "s3": "#00b894",
    },
    "dark": {
        "surface": "#191919", "page": "#0b0b0b", "ink": "#efefef", "ink2": "#9c9c9c",
        "grid": "#303030", "axis": "#474747", "muted": "#555555",
        "s1": "#338ced", "s2": "#e76624", "s3": "#00a888",
    },
}
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'


def _usd(x: float) -> str:
    x = float(x)
    if abs(x) >= 1e6:
        return f"${x / 1e6:.2f}M"
    if abs(x) >= 1e3:
        return f"${x / 1e3:.0f}K"
    return f"${x:,.0f}"


def _layout(fig: go.Figure, t: dict, title: str, ytitle: str = "", xtitle: str = "", height: int = 320,
            legend: bool = False) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=15, color=t["ink"]), x=0, xanchor="left"),
        paper_bgcolor=t["surface"], plot_bgcolor=t["surface"],
        font=dict(family=FONT, color=t["ink2"], size=12),
        height=height, margin=dict(l=60, r=24, t=48, b=48),
        showlegend=legend,
        legend=dict(orientation="h", y=1.02, yanchor="bottom", x=1, xanchor="right", font=dict(color=t["ink2"])),
        hoverlabel=dict(bgcolor=t["surface"], bordercolor=t["axis"], font=dict(color=t["ink"], family=FONT)),
        bargap=0.45,
    )
    fig.update_xaxes(showgrid=False, linecolor=t["axis"], linewidth=1, ticks="", title=xtitle,
                     title_font=dict(color=t["ink2"]))
    fig.update_yaxes(gridcolor=t["grid"], gridwidth=1, zeroline=True, zerolinecolor=t["axis"],
                     zerolinewidth=1, linecolor=t["axis"], title=ytitle, title_font=dict(color=t["ink2"]))
    return fig


def _ref_line(fig: go.Figure, t: dict, y: float, label: str, axis: str = "y") -> None:
    if axis == "y":
        fig.add_hline(y=y, line=dict(color=t["ink2"], width=1.5, dash="6px,4px"),
                      annotation_text=label, annotation_position="top right",
                      annotation_font=dict(color=t["ink2"], size=11))
    else:
        fig.add_vline(x=y, line=dict(color=t["ink2"], width=1.5, dash="6px,4px"),
                      annotation_text=label, annotation_position="top",
                      annotation_font=dict(color=t["ink2"], size=11))


def build_figures(t: dict, results: dict, pipe: dict, bt: pd.DataFrame, mc: dict,
                  engaged: pd.DataFrame, cur: pd.DataFrame) -> dict[str, dict]:
    figs = {}

    # 1. Monthly bookings
    m = pipe["monthly"].copy()
    m["month"] = pd.to_datetime(m["month"])
    f = go.Figure(go.Bar(x=m["month"], y=m["bookings"], marker=dict(color=t["s1"], cornerradius=4, line=dict(width=0)),
                         hovertemplate="%{x|%b %Y}<br>Bookings $%{y:,.0f}<extra></extra>"))
    figs["monthly"] = _layout(f, t, "Won bookings by month", "Bookings (USD)")
    figs["monthly"].update_yaxes(tickprefix="$", tickformat="~s")

    # 2. New engagements by month (pipeline creation)
    e = engaged[engaged["month"] >= "2016-11"]
    f = go.Figure(go.Bar(x=e["month"], y=e["engaged"], marker=dict(color=t["s1"], cornerradius=4, line=dict(width=0)),
                         hovertemplate="%{x}<br>%{y:,} deals entered Engaging<extra></extra>"))
    figs["engaged"] = _layout(f, t, "New deals entering the pipeline, by month", "Deals")

    # 3. Win rate by product with 95% CI
    wr = pipe["win_rate_tables"]["product"].sort_values("win_rate")
    overall = results["pipeline"]["kpi"]["win_rate"]
    f = go.Figure(go.Scatter(
        x=wr["win_rate"], y=wr["segment"], mode="markers",
        marker=dict(color=t["s1"], size=10, line=dict(color=t["surface"], width=2)),
        error_x=dict(type="data", symmetric=False, array=wr["ci_high"] - wr["win_rate"],
                     arrayminus=wr["win_rate"] - wr["ci_low"], color=t["s1"], thickness=2, width=0),
        customdata=np.stack([wr["won"], wr["closed"], wr["ci_low"], wr["ci_high"]], axis=1),
        hovertemplate="%{y}<br>Win rate %{x:.1%} (95% CI %{customdata[2]:.1%} to %{customdata[3]:.1%})"
                      "<br>%{customdata[0]:,} won of %{customdata[1]:,} closed<extra></extra>"))
    _layout(f, t, "Win rate by product, with 95% confidence intervals", xtitle="Win rate", height=340)
    f.update_xaxes(tickformat=".0%", showgrid=True, gridcolor=t["grid"], range=[0.35, 0.85])
    f.update_yaxes(showgrid=False)
    _ref_line(f, t, overall, f"All products {overall:.1%}", axis="x")
    figs["winrate"] = f

    # 4. Current open pipeline by age
    cur = cur.copy()
    order = ["0-30", "31-60", "61-90", "91-120", "120+"]
    agg = cur.groupby("age_bucket")["list_price"].sum().reindex(order).fillna(0)
    stale_from = results["pipeline"]["stale"]["stale_threshold_days"]
    colors = [t["s1"] if b in ("0-30", "31-60", "61-90") else t["muted"] for b in order]
    f = go.Figure(go.Bar(x=[f"{b} days" for b in order], y=agg.values, marker=dict(color=colors, cornerradius=4, line=dict(width=0)),
                         text=[_usd(v) for v in agg.values], textposition="outside",
                         textfont=dict(color=t["ink"]),
                         hovertemplate="Age %{x}<br>Open value $%{y:,.0f}<extra></extra>"))
    figs["age"] = _layout(f, t, f"Open pipeline value by deal age on 31 Dec 2017 (gray: older than most won deals take)",
                          "List value (USD)", "Days since the deal entered Engaging")
    figs["age"].update_yaxes(tickprefix="$", tickformat="~s")

    # 5. Quota method accuracy
    qs = pd.DataFrame(results["quota"]["methods"]).sort_values("wape", ascending=False)
    rec = results["quota"]["recommended_method"]
    f = go.Figure(go.Bar(
        y=qs["label"], x=qs["wape"], orientation="h",
        marker=dict(color=[t["s1"] if mm == rec else t["muted"] for mm in qs["method"]], cornerradius=4, line=dict(width=0)),
        text=[f"{v:.0%}" for v in qs["wape"]], textposition="outside", textfont=dict(color=t["ink"]),
        hovertemplate="%{y}<br>Quota error (WAPE) %{x:.1%}<extra></extra>"))
    _layout(f, t, "Quota error by method, Q3-Q4 2017 backtest (lower is better)", xtitle="Weighted absolute % error", height=300)
    f.update_layout(bargap=0.6)
    f.update_xaxes(tickformat=".0%", showgrid=True, gridcolor=t["grid"], range=[0, qs["wape"].max() * 1.25])
    figs["quota"] = f

    # 6. Attainment spread by method
    sub = bt[bt["quarter"].isin(["2017-Q3", "2017-Q4"])]
    f = go.Figure()
    for mm in ["equal", "pipeline", "blend", "history"]:
        g = sub[sub["method"] == mm]
        f.add_trace(go.Box(x=g["attainment"], name=quota.METHOD_LABELS[mm], boxpoints="all", jitter=0.4,
                           pointpos=0, marker=dict(color=t["s1"] if mm == rec else t["muted"], size=6),
                           line=dict(color=t["s1"] if mm == rec else t["ink2"], width=1.5),
                           fillcolor="rgba(0,0,0,0)", customdata=g[["rep", "quarter"]],
                           hovertemplate="%{customdata[0]} (%{customdata[1]})<br>Attainment %{x:.0%}<extra></extra>"))
    _layout(f, t, "Rep quota attainment by method (each dot is one rep in one quarter)", xtitle="Attainment", height=340)
    f.update_xaxes(tickformat=".0%", showgrid=True, gridcolor=t["grid"])
    _ref_line(f, t, 1.0, "100% of quota", axis="x")
    figs["attainment"] = f

    # 7. Payout curves
    a = np.linspace(0, 2.6, 261)
    f = go.Figure()
    for (key, plan), col in zip(comp.PLANS.items(), [t["muted"], t["s2"], t["s1"]]):
        y = plan.curve(a)
        f.add_trace(go.Scatter(x=a, y=y, name=plan.name, mode="lines", line=dict(color=col, width=2, shape="linear"),
                               hovertemplate=plan.name + "<br>Attainment %{x:.0%} -> payout %{y:.2f}x OTI<extra></extra>"))
    _layout(f, t, "Payout curves: payout as a multiple of on-target incentive", "Payout (x OTI)", "Quota attainment",
            height=340, legend=True)
    f.update_xaxes(tickformat=".0%", showgrid=True, gridcolor=t["grid"])
    figs["curves"] = f

    # 8. Forecast distribution
    base = mc["base"]
    sample = base["team_bookings_sample"]
    f = go.Figure(go.Histogram(x=sample, nbinsx=40, marker=dict(color=t["s1"], line=dict(color=t["surface"], width=1)),
                               hovertemplate="Bookings %{x}<br>%{y} of 2,000 shown draws<extra></extra>"))
    _layout(f, t, "Simulated 2018-Q1 bookings (20,000 draws; 2,000 shown)", "Draws", "Team bookings (USD)", height=320)
    f.update_xaxes(tickprefix="$", tickformat="~s",
                   range=[min(sample.min(), base["team_target"]) * 0.9, max(sample.max(), base["team_target"]) * 1.05])
    _ref_line(f, t, base["team_target"], f"Planned target {_usd(base['team_target'])}", axis="x")
    figs["forecast"] = f

    # 9. Forecast backtest
    v = pd.DataFrame(results["forecast"]["backtest_value_by_snapshot"])
    fm = results["forecast"]["final_model"]
    f = go.Figure([
        go.Bar(x=v["snapshot"].str[:10], y=v["actual_won_value"], name="Actually won in next 90 days",
               marker=dict(color=t["s1"], cornerradius=4, line=dict(width=0)),
               hovertemplate="%{x}<br>Actual $%{y:,.0f}<extra></extra>"),
        go.Bar(x=v["snapshot"].str[:10], y=v[f"expected_{fm}"], name="Model forecast",
               marker=dict(color=t["s2"], cornerradius=4, line=dict(width=0)),
               hovertemplate="%{x}<br>Forecast $%{y:,.0f}<extra></extra>"),
        go.Bar(x=v["snapshot"].str[:10], y=v["expected_constant_rate"], name="Flat-rate baseline",
               marker=dict(color=t["s3"], cornerradius=4, line=dict(width=0)),
               hovertemplate="%{x}<br>Baseline $%{y:,.0f}<extra></extra>"),
    ])
    _layout(f, t, "Pipeline forecast vs what actually closed (backtest)", "Won value (USD)", "Snapshot date",
            height=340, legend=True)
    f.update_layout(bargap=0.35, bargroupgap=0.12)
    f.update_xaxes(type="category")
    f.update_yaxes(tickprefix="$", tickformat="~s")
    figs["backtest"] = f

    return {k: json.loads(fig.to_json()) for k, fig in figs.items()}


def _table(df: pd.DataFrame, fmt: dict | None = None) -> str:
    fmt = fmt or {}
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    rows = []
    for _, r in df.iterrows():
        cells = []
        for c in df.columns:
            val = r[c]
            s = fmt[c](val) if c in fmt and pd.notna(val) else ("" if pd.isna(val) else str(val))
            num = isinstance(val, (int, float, np.integer, np.floating))
            cells.append(f'<td class="{"num" if num else ""}">{html.escape(s)}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return f'<table><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def write(path: Path, results: dict, pipe: dict, bt: pd.DataFrame, paid: pd.DataFrame, mc: dict,
          engaged: pd.DataFrame, cur: pd.DataFrame) -> None:
    figs = {name: build_figures(t, results, pipe, bt, mc, engaged, cur) for name, t in THEMES.items()}
    k = results["pipeline"]["kpi"]
    st = results["pipeline"]["stale"]
    base = results["forecast"]["monte_carlo"]["base"]
    pct = lambda x: f"{x:.1%}"
    usd = lambda x: _usd(x)

    comp_eval = pd.DataFrame(results["comp"]["evaluation"])
    comp_eval = comp_eval[comp_eval["method"].isin(["equal", "history"])][[
        "method", "plan_name", "cost_of_sales", "payout_vs_oti_budget", "max_single_payout_x_oti",
        "windfalls_over_2x", "paid_below_50pct"]].rename(columns={
            "method": "Quota method", "plan_name": "Plan", "cost_of_sales": "Cost of sales",
            "payout_vs_oti_budget": "Paid vs budget", "max_single_payout_x_oti": "Largest payout (x OTI)",
            "windfalls_over_2x": "Payouts over 2x OTI", "paid_below_50pct": "Paid below 50% attainment"})
    comp_eval["Quota method"] = comp_eval["Quota method"].map(quota.METHOD_LABELS)

    tables = {
        "monthly": _table(pipe["monthly"].assign(month=lambda d: pd.to_datetime(d["month"]).dt.strftime("%Y-%m")),
                          {"bookings": usd}),
        "engaged": _table(engaged),
        "winrate": _table(pipe["win_rate_tables"]["product"][["segment", "won", "lost", "win_rate", "ci_low", "ci_high"]],
                          {"win_rate": pct, "ci_low": pct, "ci_high": pct}),
        "age": _table(cur.groupby("age_bucket").agg(deals=("list_price", "size"), list_value=("list_price", "sum"),
                                                    expected_value=("p_win", lambda s: float((s * cur.loc[s.index, "list_price"]).sum())))
                      .reset_index(), {"list_value": usd, "expected_value": usd}),
        "quota": _table(pd.DataFrame(results["quota"]["methods"])[["label", "wape", "share_at_or_above_100", "share_below_50",
                                                                     "attainment_p10", "attainment_p90"]],
                        {"wape": pct, "share_at_or_above_100": pct, "share_below_50": pct,
                         "attainment_p10": pct, "attainment_p90": pct}),
        "attainment": "<p>Every rep-quarter is in <code>outputs/tableau/quota_backtest.csv</code>.</p>",
        "curves": _table(pd.DataFrame({"Attainment": [0.4, 0.5, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5], **{
            p.name: [p.payout_multiple(x) for x in [0.4, 0.5, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5]] for p in comp.PLANS.values()}}),
            {"Attainment": pct, **{p.name: (lambda x: f"{x:.2f}x") for p in comp.PLANS.values()}}),
        "forecast": _table(pd.DataFrame([{"Scenario": s, "P10": usd(v["bookings_p10"]), "Median": usd(v["bookings_p50"]),
                                          "P90": usd(v["bookings_p90"]), "Target": usd(v["team_target"]),
                                          "P(hit target)": pct(v["p_team_hits_target"]),
                                          "Reps expected below 50%": f"{v['expected_reps_below_50pct']:.1f} of {v['reps']}"}
                                         for s, v in results["forecast"]["monte_carlo"].items()])),
        "backtest": _table(pd.DataFrame(results["forecast"]["backtest_value_by_snapshot"])[
            ["snapshot", "open_deals", "actual_won_value", f"expected_{results['forecast']['final_model']}", "expected_constant_rate"]]
            .assign(snapshot=lambda d: d["snapshot"].str[:10]),
            {"actual_won_value": usd, f"expected_{results['forecast']['final_model']}": usd, "expected_constant_rate": usd}),
    }

    rows = []
    for key, label in [("base", "Keep target: last quarter + 5%"),
                       ("downside_new_business_-25pct", "Keep target, new business 25% lower"),
                       ("forecast_based_target", "Reset target to forecast median")]:
        v = results["forecast"]["monte_carlo"][key]
        c = v["plans"]["capped"]
        rows.append({"Scenario": label, "Team target": usd(v["team_target"]), "Median bookings": usd(v["bookings_p50"]),
                     "P(team hits target)": pct(v["p_team_hits_target"]),
                     "Reps below 50% (earn nothing)": f"{v['expected_reps_below_50pct']:.1f} of {v['reps']}",
                     "Incentive cost (median)": usd(c["cost_p50"]), "Cost of sales": pct(c["cost_of_sales_p50"]),
                     "P(over incentive budget)": pct(c["p_over_budget"])})
    tables["decision"] = _table(pd.DataFrame(rows))

    sections = [
        ("Pipeline health", [
            ("monthly", "From April on, bookings ran between $0.7M and $1.3M a month, about $3M a quarter."),
            ("winrate", "Win rate does not differ significantly by product (chi-square p = "
                        f"{results['pipeline']['win_rate_tests']['product']['p_value']:.2f}), and the same holds for sector, region, "
                        "manager and rep. Win rate is not the lever; deal volume and mix are."),
            ("age", f"{pct(st['stale_value_share'])} of open Engaging value ({usd(st['stale_value'])}) is older than "
                    f"{st['stale_threshold_days']} days, the age by which 95% of won deals had already closed."),
            ("engaged", "New pipeline creation fell sharply in Nov-Dec 2017. Q4 bookings did not show it because they were "
                        "fed by Q3 pipeline; 2018-Q1 will."),
        ]),
        ("Quota setting", [
            ("quota", "Splitting the team target by each rep's last two quarters of bookings cuts quota error from 42% to 24% "
                      "compared with an equal split (paired bootstrap 95% CI for the difference: -29 to -6 points). "
                      "Blending in open pipeline adds nothing measurable, so the simpler method is recommended."),
            ("attainment", "With equal quotas, 18% of rep-quarters land below 50% attainment (vs 5% with historical share), "
                           "and a few top reps reach 345%: unreachable quotas for some, windfalls for others."),
        ]),
        ("Incentive plan design", [
            ("curves", "All three plans pay 1x OTI at 100% attainment; they differ in how they treat low and high performers."),
        ]),
        ("Next quarter", [
            ("forecast", f"Median forecast {usd(base['bookings_p50'])} vs a planned target of {usd(base['team_target'])}: "
                         + (f"the target was reached in none of the {base['draws']:,} simulated quarters." if base['p_team_hits_target'] == 0
                          else f"the team reaches it in {pct(base['p_team_hits_target'])} of simulated quarters.")),
            ("backtest", "The forecast model is a deal-age win rate learned from the latest month; it beat logistic "
                         "regression and gradient boosting in the backtest. All models over-forecast, so the simulation "
                         "re-applies the backtest's actual/forecast ratios as model error."),
        ]),
    ]

    tiles = [
        ("2017 bookings", usd(k["bookings"]), f"{int(k['won_deals']):,} won deals"),
        ("Win rate", pct(k["win_rate"]), "won / (won + lost)"),
        ("Open pipeline, on paper", usd(k["open_pipeline_value"]), f"{pct(st['stale_value_share'])} of Engaging value is stale"),
        ("2018-Q1 forecast (median)", usd(base["bookings_p50"]), f"vs {usd(base['team_target'])} planned target"),
    ]

    body = []
    for sec, items in sections:
        body.append(f"<h2>{html.escape(sec)}</h2>")
        for key, caption in items:
            body.append(f'<figure class="card"><div class="chart" id="c-{key}"></div>'
                        f'<figcaption>{html.escape(caption)}</figcaption>'
                        f'<details><summary>Table view</summary>{tables[key]}</details></figure>')
        if sec == "Next quarter":
            body.append('<figure class="card"><h3>Decision for leadership: how to set the 2018-Q1 target</h3>'
                        + tables["decision"]
                        + "<figcaption>Keeping last quarter + 5% leaves about half the team below the 50% threshold, "
                        "earning nothing, which is a retention risk. Resetting the target to the forecast pays out about the "
                        "full incentive budget, but cost of sales almost doubles because revenue itself is lower. This is a "
                        "trade-off for sales leadership and finance to decide, not a modelling question.</figcaption></figure>")
        if sec == "Incentive plan design":
            body.append('<figure class="card"><h3>Backtest: what each plan would have cost in Q3-Q4 2017</h3>'
                        + _table(comp_eval, {"Cost of sales": pct, "Paid vs budget": pct,
                                             "Largest payout (x OTI)": lambda x: f"{x:.2f}x"})
                        + "<figcaption>With equal quotas, the uncapped accelerator paid one rep "
                        f"{comp_eval['Largest payout (x OTI)'].max():.1f}x their target incentive. Accurate quotas remove most windfalls; "
                        "the cap removes the rest at almost no cost difference.</figcaption></figure>")

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sales quota and incentive compensation analytics</title>
<style>
:root {{ color-scheme: light; --surface:#ffffff; --page:#f9f9f9; --ink:#191919; --ink2:#666666; --grid:#e7e7e7; --ring:rgba(11,11,11,0.10); }}
:root[data-theme="dark"] {{ color-scheme: dark; --surface:#191919; --page:#0b0b0b; --ink:#efefef; --ink2:#9c9c9c; --grid:#303030; --ring:rgba(255,255,255,0.10); }}
body {{ margin:0; background:var(--page); color:var(--ink); font-family:{FONT}; }}
main {{ max-width:1080px; margin:0 auto; padding:32px 20px 64px; }}
header {{ display:flex; justify-content:space-between; align-items:flex-start; gap:16px; }}
h1 {{ font-size:26px; margin:0 0 6px; }} h2 {{ font-size:19px; margin:36px 0 12px; }} h3 {{ font-size:15px; margin:0 0 10px; }}
.sub {{ color:var(--ink2); margin:0; max-width:760px; line-height:1.5; }}
button {{ font:inherit; color:var(--ink); background:var(--surface); border:1px solid var(--ring); border-radius:8px; padding:6px 12px; cursor:pointer; }}
.tiles {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:12px; margin-top:24px; }}
.tile {{ background:var(--surface); border:1px solid var(--ring); border-radius:12px; padding:16px; }}
.tile .label {{ color:var(--ink2); font-size:13px; }} .tile .value {{ font-size:28px; font-weight:600; margin:6px 0 2px; }}
.tile .note {{ color:var(--ink2); font-size:12px; }}
.card {{ background:var(--surface); border:1px solid var(--ring); border-radius:12px; padding:16px; margin:0 0 16px; }}
figcaption {{ color:var(--ink); font-size:14px; line-height:1.5; margin-top:8px; }}
details {{ margin-top:8px; color:var(--ink2); font-size:13px; }} summary {{ cursor:pointer; }}
table {{ border-collapse:collapse; width:100%; margin-top:8px; font-size:13px; }}
th, td {{ text-align:left; padding:6px 8px; border-bottom:1px solid var(--grid); color:var(--ink); }}
th {{ color:var(--ink2); font-weight:600; }} td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
footer {{ color:var(--ink2); font-size:12px; margin-top:40px; line-height:1.6; }}
</style></head>
<body><main>
<header><div><h1>Sales quota &amp; incentive compensation analytics</h1>
<p class="sub">A B2B sales team's 2017 CRM data (8,800 opportunities, 30 active reps): pipeline health, quota-setting methods,
commission plan design and a 2018-Q1 forecast. Every method is backtested on data it could not see.</p></div>
<button id="theme" type="button">Dark mode</button></header>
<section class="tiles">{"".join(f'<div class="tile"><div class="label">{html.escape(l)}</div><div class="value">{html.escape(v)}</div><div class="note">{html.escape(n)}</div></div>' for l, v, n in tiles)}</section>
{"".join(body)}
<footer>Data: Maven Analytics "CRM Sales Opportunities" (public sample dataset). On-target incentive (${results['assumptions']['annual_oti']:,.0f}/year)
and quota stretch ({results['assumptions']['quota_stretch']:.0%}) are assumptions, not data. Generated by <code>qca analyze</code>.</footer>
</main>
<script>{get_plotlyjs()}</script>
<script>
const FIGS = {json.dumps(figs)};
const root = document.documentElement;
function theme() {{ return root.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'); }}
function draw() {{
  const t = theme(); root.dataset.theme = t;
  document.getElementById('theme').textContent = t === 'dark' ? 'Light mode' : 'Dark mode';
  for (const [k, fig] of Object.entries(FIGS[t])) {{
    Plotly.react('c-' + k, fig.data, fig.layout, {{displayModeBar: false, responsive: true}});
  }}
}}
document.getElementById('theme').addEventListener('click', () => {{ root.dataset.theme = theme() === 'dark' ? 'light' : 'dark'; draw(); }});
draw();
</script></body></html>"""
    path.write_text(page, encoding="utf-8")
