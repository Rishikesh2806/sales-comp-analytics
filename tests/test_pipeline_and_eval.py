import sys
from pathlib import Path

import pandas as pd
import pytest

from qca import pipeline

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from run_eval import results_match  # noqa: E402


def test_wilson_ci_contains_the_estimate_and_is_bounded():
    lo, hi = pipeline.wilson_ci(63, 100)
    assert 0 < lo < 0.63 < hi < 1
    lo0, hi0 = pipeline.wilson_ci(0, 10)
    assert lo0 == pytest.approx(0, abs=1e-12) and hi0 > 0


def test_unknown_dimension_is_rejected(con):
    with pytest.raises(ValueError):
        pipeline.win_rate_by(con, "rep; DROP TABLE dim_rep")


def test_cleaning_fixed_every_product_price(con):
    assert con.execute("SELECT count(*) FROM fact_opportunity WHERE list_price IS NULL").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM dim_account WHERE sector = 'technolgy'").fetchone()[0] == 0


def test_kpis_reconcile_with_raw_source(con):
    raw = con.execute("SELECT sum(TRY_CAST(close_value AS DOUBLE)) FROM raw_pipeline WHERE deal_stage = 'Won'").fetchone()[0]
    clean = pipeline.summary(con)["kpi"]["bookings"]
    assert clean == pytest.approx(raw)


def test_eval_matcher():
    gold = pd.DataFrame({"r": ["West", "East"], "v": [0.6315, 0.62]})
    assert results_match(gold, pd.DataFrame({"region": ["east", "West"], "rate": [62.0, 63.15]}), ordered=False)[0]
    assert not results_match(gold, pd.DataFrame({"region": ["East", "West"], "rate": [0.6315, 0.62]}), ordered=False)[0]
    assert not results_match(gold, pd.DataFrame({"region": ["West"], "rate": [0.6315]}), ordered=False)[0]
    assert not results_match(gold, None, ordered=False)[0]
