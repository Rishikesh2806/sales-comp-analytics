"""Quota setting: four ways to split a team target across reps, backtested without look-ahead.

For each backtest quarter Q, every quota is computed only from data that existed before
Q started (deals closed before Q, deals open on Q's first day). We then compare each
rep's quota with what they actually booked in Q.
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from qca.config import ASSUMPTIONS

QUARTERS = {
    "2017-Q1": ("2017-01-01", "2017-04-01"),
    "2017-Q2": ("2017-04-01", "2017-07-01"),
    "2017-Q3": ("2017-07-01", "2017-10-01"),
    "2017-Q4": ("2017-10-01", "2018-01-01"),
    "2018-Q1": ("2018-01-01", "2018-04-01"),
}
# Q1 2017 is the dataset's ramp-up (deals only start in Oct 2016), so it is used as
# history only. Q2 has one ramp quarter of history; Q3 and Q4 are the clean tests.
BACKTEST_QUARTERS = ["2017-Q2", "2017-Q3", "2017-Q4"]
METHODS = ["equal", "history", "pipeline", "blend"]
METHOD_LABELS = {
    "equal": "Equal split",
    "history": "Historical share",
    "pipeline": "Open-pipeline share",
    "blend": "Blend (50% history, 50% pipeline)",
}


def _prev(q: str) -> str:
    keys = list(QUARTERS)
    return keys[keys.index(q) - 1]


def inputs_for_quarter(con: duckdb.DuckDBPyConnection, q: str) -> pd.DataFrame:
    """Per-rep planning inputs known on the first day of quarter q."""
    start, _ = QUARTERS[q]
    prev_start, _ = QUARTERS[_prev(q)]
    # Stale threshold learned only from deals won before the quarter starts.
    stale_days = con.execute(
        "SELECT quantile_cont(cycle_days, 0.95) FROM fact_opportunity WHERE is_won AND close_date < ?",
        [start],
    ).fetchone()[0]
    return con.execute(
        """
        SELECT
            r.rep,
            r.region,
            r.manager,
            -- bookings in the immediately preceding quarter
            COALESCE(sum(f.close_value) FILTER (WHERE f.is_won AND f.close_date >= ? AND f.close_date < ?), 0)
                AS prev_q_bookings,
            -- bookings in the two preceding quarters (less noisy than one)
            COALESCE(sum(f.close_value) FILTER (WHERE f.is_won AND f.close_date < ?
                AND f.close_date >= ?::DATE - INTERVAL 6 MONTH), 0) AS trailing_2q_bookings,
            -- open, non-stale pipeline on day one, at list price
            COALESCE(sum(f.list_price) FILTER (WHERE f.engage_date < ?
                AND (f.close_date IS NULL OR f.close_date >= ?)
                AND date_diff('day', f.engage_date, ?::DATE) <= ?), 0) AS open_pipeline
        FROM dim_rep r
        JOIN fact_opportunity f USING (rep)
        WHERE r.has_opportunities
        GROUP BY ALL
        ORDER BY r.rep
        """,
        [prev_start, start, start, start, start, start, start, stale_days],
    ).df()


def actual_bookings(con: duckdb.DuckDBPyConnection, q: str) -> pd.Series:
    start, end = QUARTERS[q]
    df = con.execute(
        """
        SELECT r.rep, COALESCE(sum(f.close_value) FILTER (WHERE f.is_won AND f.close_date >= ? AND f.close_date < ?), 0) AS actual
        FROM dim_rep r JOIN fact_opportunity f USING (rep)
        WHERE r.has_opportunities GROUP BY 1
        """,
        [start, end],
    ).df()
    return df.set_index("rep")["actual"]


def set_quotas(inputs: pd.DataFrame, stretch: float = ASSUMPTIONS.quota_stretch) -> pd.DataFrame:
    """Team target = last quarter's team bookings x (1 + stretch), split four ways."""
    df = inputs.copy()
    team_target = df["prev_q_bookings"].sum() * (1 + stretch)
    n = len(df)
    hist_share = df["trailing_2q_bookings"] / df["trailing_2q_bookings"].sum()
    pipe_share = df["open_pipeline"] / df["open_pipeline"].sum()
    shares = {
        "equal": pd.Series(1.0 / n, index=df.index),
        "history": hist_share,
        "pipeline": pipe_share,
        "blend": 0.5 * hist_share + 0.5 * pipe_share,
    }
    for m in METHODS:
        df[f"quota_{m}"] = team_target * shares[m]
    df.attrs["team_target"] = team_target
    return df


def backtest(con: duckdb.DuckDBPyConnection, quarters: list[str] = BACKTEST_QUARTERS) -> pd.DataFrame:
    """One row per (quarter, rep, method) with quota, actual and attainment."""
    rows = []
    for q in quarters:
        plan = set_quotas(inputs_for_quarter(con, q))
        actual = actual_bookings(con, q)
        for _, r in plan.iterrows():
            for m in METHODS:
                quota = r[f"quota_{m}"]
                act = float(actual.get(r["rep"], 0.0))
                rows.append({
                    "quarter": q, "rep": r["rep"], "region": r["region"], "method": m,
                    "quota": quota, "actual": act, "attainment": act / quota if quota else np.nan,
                    "team_target": plan.attrs["team_target"],
                })
    return pd.DataFrame(rows)


def score(bt: pd.DataFrame, quarters: list[str] | None = None) -> pd.DataFrame:
    """How good is each method? Lower error and tighter attainment spread are better."""
    if quarters:
        bt = bt[bt["quarter"].isin(quarters)]
    out = []
    for m, g in bt.groupby("method"):
        att = g["attainment"]
        out.append({
            "method": m,
            "label": METHOD_LABELS[m],
            "rep_quarters": len(g),
            # weighted absolute percentage error: sum|quota-actual| / sum(actual)
            "wape": (g["quota"] - g["actual"]).abs().sum() / g["actual"].sum(),
            "median_abs_log_attainment": float(np.median(np.abs(np.log(att.clip(lower=1e-6))))),
            "attainment_p10": float(att.quantile(0.10)),
            "attainment_p90": float(att.quantile(0.90)),
            "attainment_p90_p10_ratio": float(att.quantile(0.90) / att.quantile(0.10)),
            "share_at_or_above_100": float((att >= 1).mean()),
            "share_below_50": float((att < 0.5).mean()),
            "share_above_150": float((att > 1.5).mean()),
        })
    return pd.DataFrame(out).sort_values("wape").reset_index(drop=True)


def team_attainment(bt: pd.DataFrame) -> pd.DataFrame:
    g = bt[bt["method"] == "equal"].groupby("quarter")
    return pd.DataFrame({"team_target": g["team_target"].first(), "team_actual": g["actual"].sum()}).assign(
        team_attainment=lambda d: d["team_actual"] / d["team_target"]
    )


def bootstrap_wape_diff(bt: pd.DataFrame, a: str, b: str, quarters: list[str], n: int = 5000,
                        seed: int = 0) -> dict:
    """Is method a really more accurate than b, or is that noise? Paired bootstrap over rep-quarters."""
    sub = bt[bt["quarter"].isin(quarters)]
    pa = sub[sub["method"] == a].set_index(["quarter", "rep"]).sort_index()
    pb = sub[sub["method"] == b].set_index(["quarter", "rep"]).sort_index()
    err_a = (pa["quota"] - pa["actual"]).abs().to_numpy()
    err_b = (pb["quota"] - pb["actual"]).abs().to_numpy()
    act = pa["actual"].to_numpy()
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(act), size=(n, len(act)))
    diffs = (err_a[idx].sum(1) - err_b[idx].sum(1)) / act[idx].sum(1)
    return {
        "a": a, "b": b,
        "wape_diff": float((err_a.sum() - err_b.sum()) / act.sum()),
        "ci95": [float(np.quantile(diffs, 0.025)), float(np.quantile(diffs, 0.975))],
        "share_of_resamples_a_better": float((diffs < 0).mean()),
    }


def recommend_next_quarter(con: duckdb.DuckDBPyConnection, method: str) -> pd.DataFrame:
    """Quotas for 2018-Q1 using the chosen method and data up to 2017-12-31."""
    plan = set_quotas(inputs_for_quarter(con, "2018-Q1"))
    plan["quota"] = plan[f"quota_{method}"]
    plan.attrs["method"] = method
    return plan
