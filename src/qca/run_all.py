"""Run the whole analysis end to end and write every output.

    uv run qca build      # download check + warehouse + data-quality report
    uv run qca analyze    # all analyses -> outputs/results.json, Tableau extracts, Excel model, dashboard
    uv run qca ask "..."  # GenAI analyst (needs GEMINI_API_KEY)
"""

from __future__ import annotations

import argparse
import json
import sys
import time

import numpy as np
import pandas as pd

from qca import comp, forecast, ingest, pipeline, quota
from qca.config import AS_OF, ASSUMPTIONS, OUT_DIR, ROOT

CLEAN_QUARTERS = ["2017-Q3", "2017-Q4"]
RECOMMENDED_QUOTA_METHOD = "history"  # justified in analyze(): as accurate as blend, simpler
RECOMMENDED_PLAN = "capped"


def _jsonable(o):
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, (pd.Timestamp,)):
        return o.isoformat()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


def cmd_build() -> None:
    results = ingest.build()
    (ROOT / "docs" / "data_quality.md").write_text(ingest.quality_report_md(results), encoding="utf-8")
    for r in results:
        print(f"  {r['rows']:>6,}  {r['check']}")
    print("Warehouse built; docs/data_quality.md written.")


def analyze() -> dict:
    t0 = time.time()
    OUT_DIR.mkdir(exist_ok=True)
    tab = OUT_DIR / "tableau"
    tab.mkdir(exist_ok=True)
    con = ingest.connect(read_only=True)

    # 1. Pipeline health
    pipe = pipeline.summary(con)
    print("pipeline done")

    # 2. Quota methods
    bt = quota.backtest(con)
    q_score = quota.score(bt, CLEAN_QUARTERS)
    q_tests = [quota.bootstrap_wape_diff(bt, a, b, CLEAN_QUARTERS) for a, b in
               [("history", "equal"), ("pipeline", "equal"), ("blend", "equal"), ("blend", "history")]]
    team = quota.team_attainment(bt)
    print("quota done")

    # 3. Comp plans on the clean backtest quarters
    paid = comp.apply_plans(bt[bt["quarter"].isin(CLEAN_QUARTERS)])
    c_eval = comp.evaluate(paid)
    print("comp done")

    # 4. Forecast model selection, then next-quarter Monte Carlo
    grid = forecast.model_grid(con)
    pred, value = forecast.backtest(con)
    calib = forecast.calibration(pred, forecast.FINAL_MODEL)
    final_model = forecast.fit_final(con)
    cur = forecast.current_pipeline(con, final_model)
    errs = (value["actual_won_value"] / value[f"expected_{forecast.FINAL_MODEL}"]).to_numpy()
    rec = quota.recommend_next_quarter(con, RECOMMENDED_QUOTA_METHOD)
    quotas_next = rec.set_index("rep")["quota"]
    nb = forecast.new_business_profile(con)
    mc = {
        "base": forecast.monte_carlo(cur, nb, quotas_next, comp.PLANS, model_error=errs),
        "downside_new_business_-25pct": forecast.monte_carlo(cur, nb, quotas_next, comp.PLANS,
                                                             new_business_scale=0.75, model_error=errs),
    }
    # What if the team target were set from the forecast median instead of last quarter + 5%?
    fc_target = mc["base"]["bookings_p50"]
    quotas_fc = quotas_next * fc_target / quotas_next.sum()
    mc["forecast_based_target"] = forecast.monte_carlo(cur, nb, quotas_fc, comp.PLANS, model_error=errs)
    print("forecast done")

    engaged = con.execute(
        "SELECT strftime(date_trunc('month', engage_date), '%Y-%m') AS month, count(*) AS engaged "
        "FROM fact_opportunity WHERE engage_date IS NOT NULL GROUP BY 1 ORDER BY 1").df()
    engaged_q = con.execute(
        "SELECT year(engage_date) || '-Q' || quarter(engage_date) AS quarter, count(*) AS engaged "
        "FROM fact_opportunity WHERE engage_date >= '2017-01-01' GROUP BY 1 ORDER BY 1").df()

    results = {
        "as_of": AS_OF,
        "assumptions": ASSUMPTIONS.__dict__,
        "pipeline": {
            "kpi": pipe["kpi"],
            "stale": pipe["stale"],
            "pricing": pipe["pricing"],
            "win_rate_tests": pipe["win_rate_tests"],
            "rep_variance_decomposition": rep_decomposition(pipe["scorecard"], con),
            "engagements_by_quarter": engaged_q.to_dict("records"),
        },
        "quota": {
            "backtest_quarters": CLEAN_QUARTERS,
            "team_attainment": team.reset_index().to_dict("records"),
            "methods": q_score.to_dict("records"),
            "paired_bootstrap": q_tests,
            "recommended_method": RECOMMENDED_QUOTA_METHOD,
            "next_quarter_team_target": float(quotas_next.sum()),
        },
        "comp": {
            "plans": {k: {"name": p.name, "description": p.description, "threshold": p.threshold,
                          "cap": None if not np.isfinite(p.cap) else p.cap,
                          "tiers": [[t.start, None if not np.isfinite(t.end) else t.end, t.rate] for t in p.tiers]}
                      for k, p in comp.PLANS.items()},
            "evaluation": c_eval.to_dict("records"),
            "recommended_plan": RECOMMENDED_PLAN,
        },
        "forecast": {
            "model_grid": grid.to_dict("records"),
            "final_model": forecast.FINAL_MODEL,
            "train_window": forecast.TRAIN_WINDOW,
            "backtest_value_by_snapshot": value.reset_index().assign(snapshot=lambda d: d["snapshot"].astype(str)).to_dict("records"),
            "calibration": calib.reset_index().to_dict("records"),
            "current_pipeline": {
                "open_engaging_deals": int(len(cur)),
                "list_value": float(cur["list_price"].sum()),
                "expected_value": float((cur["p_win"] * cur["list_price"]).sum()),
            },
            "monte_carlo": {k: {kk: vv for kk, vv in v.items() if kk != "team_bookings_sample"} for k, v in mc.items()},
        },
        "runtime_seconds": round(time.time() - t0, 1),
    }
    (OUT_DIR / "results.json").write_text(json.dumps(results, indent=2, default=_jsonable), encoding="utf-8")

    # Tableau-ready extracts (tidy, one grain per file)
    con.execute("SELECT * FROM fact_opportunity LEFT JOIN dim_account USING (account) LEFT JOIN dim_rep USING (rep)").df() \
        .to_csv(tab / "opportunities.csv", index=False)
    pipe["scorecard"].to_csv(tab / "rep_scorecard.csv", index=False)
    pipe["monthly"].to_csv(tab / "monthly_bookings.csv", index=False)
    bt.to_csv(tab / "quota_backtest.csv", index=False)
    paid.melt(id_vars=["quarter", "rep", "region", "method", "quota", "actual", "attainment"],
              value_vars=[f"payout_{k}" for k in comp.PLANS], var_name="plan", value_name="payout") \
        .assign(plan=lambda d: d["plan"].str.removeprefix("payout_")).to_csv(tab / "comp_backtest.csv", index=False)
    cur.to_csv(tab / "current_pipeline_scored.csv", index=False)
    rec[["rep", "region", "manager", "prev_q_bookings", "trailing_2q_bookings", "quota"]] \
        .to_csv(tab / "quota_2018Q1.csv", index=False)
    engaged.to_csv(tab / "engagements_by_month.csv", index=False)

    from qca import dashboard, excel_model  # imported here: heavier deps
    excel_model.write(OUT_DIR / "comp_plan_model.xlsx", rec, paid)
    dashboard.write(OUT_DIR / "dashboard.html", results, pipe, bt, paid, mc, engaged, cur)
    print(f"done in {time.time() - t0:.1f}s -> outputs/")
    return results


def rep_decomposition(scorecard: pd.DataFrame, con) -> dict:
    """Why do reps book different amounts? log(bookings) = log(closed deals) + log(win rate) + log(avg deal).
    Each part's share of the variance of log(bookings) is cov(part, total) / var(total)."""
    df = scorecard.dropna(subset=["bookings"]).copy()
    closed = con.execute("SELECT rep, count(*) FILTER (WHERE is_closed) AS closed FROM fact_opportunity GROUP BY 1").df()
    df = df.merge(closed, on="rep")
    parts = {"deal_volume": np.log(df["closed"]), "win_rate": np.log(df["win_rate"]), "avg_deal_size": np.log(df["avg_deal"])}
    total = np.log(df["bookings"])
    var = total.var()
    shares = {k: float(np.cov(v, total)[0, 1] / var) for k, v in parts.items()}
    return {"reps": int(len(df)), "variance_share": shares,
            "bookings_max_min_ratio": float(df["bookings"].max() / df["bookings"].min())}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="qca")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    sub.add_parser("analyze")
    ask = sub.add_parser("ask")
    ask.add_argument("question")
    args = ap.parse_args(argv)
    if args.cmd == "build":
        cmd_build()
    elif args.cmd == "analyze":
        analyze()
    elif args.cmd == "ask":
        from qca import assistant
        ans = assistant.ask(args.question)
        print(assistant.format_answer(ans))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
