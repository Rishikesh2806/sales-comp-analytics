"""Deal-level win probability, backtested on past pipeline snapshots, and a Monte Carlo
forecast of next-quarter bookings and incentive cost.

Snapshot method: on date s, the open pipeline is every deal engaged before s and not yet
closed on s. The label is "won within the next 90 days". Each test snapshot is scored by
a model trained only on snapshots whose 90-day outcome window had fully ended by s, so the
model never sees an outcome from the future.

Leakage note: in this CRM extract, closed deals always have an account but most open deals
do not. "Account known" would therefore reveal the outcome, so account, sector and segment
are deliberately NOT used as features.
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.compose import ColumnTransformer

from qca.config import AS_OF, ASSUMPTIONS, SEED

SNAPSHOTS = pd.date_range("2017-03-01", "2017-10-01", freq="MS")
TEST_SNAPSHOTS = pd.date_range("2017-07-01", "2017-10-01", freq="MS")
AGE_BINS = [-1, 30, 60, 90, 120, 100_000]
AGE_LABELS = ["0-30", "31-60", "61-90", "91-120", "120+"]
CAT = ["product", "region", "age_bucket"]
NUM = ["age_days", "log_price", "rep_win_rate"]


def snapshot(con: duckdb.DuckDBPyConnection, s: pd.Timestamp | str, horizon: int = ASSUMPTIONS.horizon_days) -> pd.DataFrame:
    """Open deals on date s, with features known on s and the 90-day outcome."""
    s = pd.Timestamp(s).date()
    df = con.execute(
        """
        WITH rep_hist AS (
            SELECT rep,
                   count(*) FILTER (WHERE is_won AND close_date < $s)    AS won_before,
                   count(*) FILTER (WHERE is_closed AND close_date < $s) AS closed_before
            FROM fact_opportunity GROUP BY rep
        ), prior AS (
            SELECT sum(won_before) / nullif(sum(closed_before), 0) AS p FROM rep_hist
        )
        SELECT
            f.opportunity_id, f.rep, f.product, r.region, f.list_price,
            date_diff('day', f.engage_date, $s::DATE) AS age_days,
            -- smoothed toward the team rate (20 pseudo-deals), so reps with few closes are not extreme
            (h.won_before + 20 * COALESCE((SELECT p FROM prior), 0.6)) / (h.closed_before + 20) AS rep_win_rate,
            f.is_won AND f.close_date < $s::DATE + to_days($h) AS won_in_horizon,
            CASE WHEN f.is_won AND f.close_date < $s::DATE + to_days($h) THEN f.close_value ELSE 0 END AS won_value
        FROM fact_opportunity f
        JOIN dim_rep r USING (rep)
        JOIN rep_hist h USING (rep)
        WHERE f.engage_date < $s AND (f.close_date IS NULL OR f.close_date >= $s)
        """,
        {"s": s, "h": horizon},
    ).df()
    df["snapshot"] = pd.Timestamp(s)
    df["log_price"] = np.log(df["list_price"])
    df["age_bucket"] = pd.cut(df["age_days"], AGE_BINS, labels=AGE_LABELS).astype(str)
    df["won_in_horizon"] = df["won_in_horizon"].astype(int)
    return df


def _features() -> ColumnTransformer:
    return ColumnTransformer([
        ("cat", OneHotEncoder(handle_unknown="ignore"), CAT),
        ("num", StandardScaler(), NUM),
    ])


class Constant:
    """'Stage-weighted pipeline' baseline: every open deal gets the same historical rate."""
    def fit(self, X, y):
        self.p = float(np.mean(y)); return self
    def predict_proba(self, X):
        return np.column_stack([np.full(len(X), 1 - self.p), np.full(len(X), self.p)])


class AgeBucketRate:
    """Historical win rate per age bucket: what a spreadsheet analyst might build."""
    def fit(self, X, y):
        d = pd.DataFrame({"b": X["age_bucket"].to_numpy(), "y": np.asarray(y)})
        self.rates = d.groupby("b")["y"].mean().to_dict(); self.p = float(d["y"].mean()); return self
    def predict_proba(self, X):
        p = X["age_bucket"].map(self.rates).fillna(self.p).to_numpy(dtype=float)
        return np.column_stack([1 - p, p])


def models() -> dict:
    return {
        "constant_rate": Constant(),
        "age_bucket_rate": AgeBucketRate(),
        "logistic": make_pipeline(_features(), LogisticRegression(max_iter=2000, C=1.0)),
        "gradient_boosting": make_pipeline(
            _features(), HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=300, random_state=SEED)
        ),
    }


# Conversion by deal age swings a lot from month to month in this data, so recent history
# predicts better than all history. TRAIN_WINDOW = how many of the latest eligible snapshots
# to train on (None = all). Chosen with model_grid(); see docs/findings.md.
TRAIN_WINDOW = 1
FINAL_MODEL = "age_bucket_rate"


def _eligible(s: pd.Timestamp, window: int | None) -> list[pd.Timestamp]:
    ok = [t for t in SNAPSHOTS if t + pd.Timedelta(days=ASSUMPTIONS.horizon_days) <= s]
    return ok if window is None else ok[-window:]


def backtest(con: duckdb.DuckDBPyConnection, window: int | None = TRAIN_WINDOW,
             snaps: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rolling-origin backtest. Returns (deal-level predictions, per-snapshot value check)."""
    snaps = snaps or {s: snapshot(con, s) for s in SNAPSHOTS}
    preds = []
    for s in TEST_SNAPSHOTS:
        train_snaps = _eligible(s, window)
        train = pd.concat([snaps[t] for t in train_snaps], ignore_index=True)
        test = snaps[s].copy()
        for name, model in models().items():
            model.fit(train[CAT + NUM], train["won_in_horizon"])
            test[f"p_{name}"] = model.predict_proba(test[CAT + NUM])[:, 1]
        test["n_train_snapshots"] = len(train_snaps)
        preds.append(test)
    pred = pd.concat(preds, ignore_index=True)
    names = list(models())
    value = pred.groupby("snapshot").apply(
        lambda g: pd.Series({
            "open_deals": len(g),
            "actual_won_value": g["won_value"].sum(),
            **{f"expected_{n}": (g[f"p_{n}"] * g["list_price"]).sum() for n in names},
        }), include_groups=False,
    )
    return pred, value


def score(pred: pd.DataFrame, value: pd.DataFrame) -> pd.DataFrame:
    y = pred["won_in_horizon"]
    rows = []
    for n in models():
        p = pred[f"p_{n}"].clip(1e-6, 1 - 1e-6)
        ape = (value[f"expected_{n}"] - value["actual_won_value"]).abs() / value["actual_won_value"]
        rows.append({
            "model": n,
            "auc": roc_auc_score(y, p) if n != "constant_rate" else 0.5,
            "brier": brier_score_loss(y, p),
            "log_loss": log_loss(y, p),
            "value_mape": float(ape.mean()),
            "value_max_ape": float(ape.max()),
        })
    return pd.DataFrame(rows)


def model_grid(con: duckdb.DuckDBPyConnection, windows=(1, 2, None)) -> pd.DataFrame:
    """Every model x training window. Only 3 windows are tried, to limit selection on the test set."""
    snaps = {s: snapshot(con, s) for s in SNAPSHOTS}
    out = []
    for w in windows:
        pred, value = backtest(con, w, snaps)
        out.append(score(pred, value).assign(train_window="all" if w is None else str(w)))
    return pd.concat(out, ignore_index=True)


def calibration(pred: pd.DataFrame, model: str, bins: int = 10) -> pd.DataFrame:
    d = pred[[f"p_{model}", "won_in_horizon"]].rename(columns={f"p_{model}": "p"})
    d["bin"] = pd.qcut(d["p"].rank(method="first"), bins, labels=False)
    return d.groupby("bin").agg(predicted=("p", "mean"), observed=("won_in_horizon", "mean"), deals=("p", "size"))


# ---------------------------------------------------------------- next-quarter forecast

def fit_final(con: duckdb.DuckDBPyConnection, model: str = FINAL_MODEL, window: int | None = TRAIN_WINDOW):
    snaps = _eligible(pd.Timestamp(AS_OF) + pd.Timedelta(days=1), window)
    train = pd.concat([snapshot(con, t) for t in snaps], ignore_index=True)
    m = models()[model]
    m.fit(train[CAT + NUM], train["won_in_horizon"])
    return m


def current_pipeline(con: duckdb.DuckDBPyConnection, model) -> pd.DataFrame:
    """Open Engaging deals on AS_OF with their win probability for the next quarter."""
    cur = snapshot(con, pd.Timestamp(AS_OF) + pd.Timedelta(days=1))
    cur["p_win"] = model.predict_proba(cur[CAT + NUM])[:, 1]
    return cur


def new_business_profile(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Per rep: deals engaged AND won inside the same quarter (not in the day-one pipeline).
    Q2-Q4 2017 only; Q1 is the dataset's ramp-up."""
    return con.execute(
        """
        SELECT rep, close_quarter, close_value
        FROM fact_opportunity
        WHERE is_won AND close_quarter IN ('2017-Q2','2017-Q3','2017-Q4')
          AND quarter(engage_date) = quarter(close_date) AND year(engage_date) = year(close_date)
        """
    ).df()


def monte_carlo(cur: pd.DataFrame, new_biz: pd.DataFrame, quotas: pd.Series, plans: dict,
                draws: int = ASSUMPTIONS.mc_draws, new_business_scale: float = 1.0,
                model_error: np.ndarray | None = None, seed: int = SEED) -> dict:
    """Simulate next-quarter bookings per rep, then the payout under each comp plan.

    Pipeline part: each open deal is won with its model probability, at list price.
    New-business part: each rep wins Poisson(avg same-quarter wins per quarter) new deals,
    with values resampled from that rep's own same-quarter wins. new_business_scale lets us
    run a downside scenario (e.g. 0.75 = new-deal creation 25% lower).
    model_error: actual/expected ratios from the backtest; each draw scales the pipeline part
    by one of them, so the forecast is as uncertain as the model has actually been.
    """
    rng = np.random.default_rng(seed)
    reps = list(quotas.index)
    rep_idx = {r: i for i, r in enumerate(reps)}
    R = len(reps)
    bookings = np.zeros((draws, R))
    pipeline_part = np.zeros(draws)

    deals = cur[cur["rep"].isin(rep_idx)]
    won = rng.random((draws, len(deals))) < deals["p_win"].to_numpy()
    vals = won * deals["list_price"].to_numpy()
    cols = deals["rep"].map(rep_idx).to_numpy()
    for j in range(R):
        bookings[:, j] += vals[:, cols == j].sum(axis=1)
    if model_error is not None and len(model_error):
        bookings *= rng.choice(np.asarray(model_error), size=draws)[:, None]
    pipeline_part = bookings.sum(axis=1).copy()

    n_quarters = new_biz["close_quarter"].nunique()
    for rep, g in new_biz.groupby("rep"):
        if rep not in rep_idx:
            continue
        lam = len(g) / n_quarters * new_business_scale
        k = rng.poisson(lam, size=draws)
        pool = g["close_value"].to_numpy()
        samples = rng.choice(pool, size=int(k.sum()))
        owner = np.repeat(np.arange(draws), k)
        bookings[:, rep_idx[rep]] += np.bincount(owner, weights=samples, minlength=draws)

    q = quotas.to_numpy()
    att = bookings / q
    oti = ASSUMPTIONS.annual_oti / 4
    team = bookings.sum(axis=1)
    result = {
        "draws": draws,
        "new_business_scale": new_business_scale,
        "team_target": float(q.sum()),
        "bookings_p10": float(np.quantile(team, 0.10)),
        "bookings_p50": float(np.quantile(team, 0.50)),
        "bookings_p90": float(np.quantile(team, 0.90)),
        "pipeline_part_p50": float(np.median(pipeline_part)),
        "p_team_hits_target": float((team >= q.sum()).mean()),
        "expected_reps_at_quota": float((att >= 1).sum(axis=1).mean()),
        "expected_reps_below_50pct": float((att < 0.5).sum(axis=1).mean()),
        "reps": R,
        "plans": {},
        "team_bookings_sample": team[:2000],
    }
    for key, plan in plans.items():
        pay = np.vectorize(plan.payout_multiple)(att) * oti
        total = pay.sum(axis=1)
        result["plans"][key] = {
            "cost_p50": float(np.median(total)),
            "cost_p90": float(np.quantile(total, 0.90)),
            "cost_p99": float(np.quantile(total, 0.99)),
            "cost_of_sales_p50": float(np.median(total / team)),
            "budget": oti * R,
            "p_over_budget": float((total > oti * R).mean()),
        }
    return result
