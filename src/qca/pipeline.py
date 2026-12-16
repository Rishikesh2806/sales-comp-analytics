"""Pipeline health: KPIs, win rates with confidence intervals, and stale-deal detection."""

from __future__ import annotations

import math

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

from qca.config import SQL_DIR

# Only these columns may be substituted into win_rate_by.sql.
WIN_RATE_DIMENSIONS = {
    "product": "product",
    "series": "series",
    "sector": "sector",
    "segment": "segment",
    "region": "region",
    "manager": "manager",
    "rep": "rep",
}


def query(con: duckdb.DuckDBPyConnection, name: str, **params) -> pd.DataFrame:
    sql = (SQL_DIR / "analysis" / f"{name}.sql").read_text(encoding="utf-8")
    for k, v in params.items():
        sql = sql.replace("{" + k + "}", str(v))
    return con.execute(sql).df()


def wilson_ci(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion (better than the normal approximation for small n)."""
    if n == 0:
        return (math.nan, math.nan)
    p = successes / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return (centre - half, centre + half)


def win_rate_by(con: duckdb.DuckDBPyConnection, dim: str) -> tuple[pd.DataFrame, dict]:
    """Win rate per segment, with a chi-square test of whether win rate depends on the dimension at all."""
    if dim not in WIN_RATE_DIMENSIONS:
        raise ValueError(f"unknown dimension {dim!r}")
    df = query(con, "win_rate_by", dim=WIN_RATE_DIMENSIONS[dim])
    df["closed"] = df["won"] + df["lost"]
    df["win_rate"] = df["won"] / df["closed"]
    cis = [wilson_ci(int(w), int(n)) for w, n in zip(df["won"], df["closed"])]
    df["ci_low"] = [c[0] for c in cis]
    df["ci_high"] = [c[1] for c in cis]
    table = df[["won", "lost"]].to_numpy()
    chi2, p, dof, _ = stats.chi2_contingency(table)
    n = table.sum()
    cramers_v = math.sqrt(chi2 / (n * (min(table.shape) - 1)))
    test = {"dimension": dim, "chi2": chi2, "dof": dof, "p_value": p, "cramers_v": cramers_v,
            "significant_at_5pct": bool(p < 0.05)}
    return df, test


def stale_pipeline(con: duckdb.DuckDBPyConnection) -> dict:
    p95, max_days = con.execute((SQL_DIR / "analysis" / "won_cycle_p95.sql").read_text()).fetchone()
    df = query(con, "stale_pipeline", stale_days=round(p95))
    stale = df[df["is_stale"]]
    total_value = df["value"].sum()
    stale_value = float(stale["value"].sum()) if len(stale) else 0.0
    return {
        "stale_threshold_days": round(p95),
        "max_won_cycle_days": int(max_days),
        "open_engaging_deals": int(df["deals"].sum()),
        "stale_deals": int(stale["deals"].sum()) if len(stale) else 0,
        "open_engaging_value": float(total_value),
        "stale_value": stale_value,
        "stale_value_share": stale_value / total_value if total_value else 0.0,
    }


def price_realization_spread(con: duckdb.DuckDBPyConnection) -> dict:
    """Do some reps discount more than others? One-way ANOVA (Kruskal-Wallis, no normality assumption)."""
    df = con.execute(
        "SELECT rep, product, price_realization FROM fact_opportunity WHERE is_won"
    ).df()
    groups = [g["price_realization"].to_numpy() for _, g in df.groupby("rep")]
    h, p = stats.kruskal(*groups)
    by_rep = df.groupby("rep")["price_realization"].mean()
    return {
        "kruskal_h": float(h),
        "p_value": float(p),
        "rep_mean_min": float(by_rep.min()),
        "rep_mean_max": float(by_rep.max()),
        "overall_mean": float(df["price_realization"].mean()),
        "share_below_list": float((df["price_realization"] < 1).mean()),
    }


def summary(con: duckdb.DuckDBPyConnection) -> dict:
    kpi = query(con, "kpi_summary").iloc[0].to_dict()
    kpi = {k: (float(v) if isinstance(v, (np.floating, float)) else int(v)) for k, v in kpi.items()}
    tests = {}
    tables = {}
    for dim in ("product", "sector", "segment", "region", "manager", "rep"):
        tables[dim], tests[dim] = win_rate_by(con, dim)
    return {
        "kpi": kpi,
        "win_rate_tests": tests,
        "win_rate_tables": tables,
        "stale": stale_pipeline(con),
        "pricing": price_realization_spread(con),
        "monthly": query(con, "monthly_bookings"),
        "scorecard": query(con, "rep_scorecard"),
    }
