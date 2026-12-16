"""Quotas and forecast features for a date must not change when we erase everything after that date."""
import pandas as pd
import pytest

from qca import forecast, quota


def _erase_future(m, cutoff: str):
    m.execute(f"DELETE FROM fact_opportunity WHERE engage_date >= DATE '{cutoff}'")
    # deals that closed after the cutoff were still open on the cutoff day
    m.execute(f"""
        UPDATE fact_opportunity
        SET deal_stage = 'Engaging', close_date = NULL, close_value = NULL,
            is_closed = false, is_won = false, cycle_days = NULL, price_realization = NULL
        WHERE close_date >= DATE '{cutoff}'
    """)


@pytest.mark.parametrize("q", ["2017-Q3", "2017-Q4"])
def test_quota_inputs_ignore_the_future(con, mem_copy, q):
    start, _ = quota.QUARTERS[q]
    real = quota.inputs_for_quarter(con, q)
    _erase_future(mem_copy, start)
    blind = quota.inputs_for_quarter(mem_copy, q)
    pd.testing.assert_frame_equal(real.reset_index(drop=True), blind.reset_index(drop=True), check_dtype=False)


def test_snapshot_features_ignore_the_future(con, mem_copy):
    s = "2017-08-01"
    cols = ["opportunity_id", "rep", "product", "age_days", "rep_win_rate", "list_price"]
    real = forecast.snapshot(con, s)[cols].sort_values("opportunity_id").reset_index(drop=True)
    _erase_future(mem_copy, s)
    blind = forecast.snapshot(mem_copy, s)[cols].sort_values("opportunity_id").reset_index(drop=True)
    pd.testing.assert_frame_equal(real, blind, check_dtype=False)


def test_backtest_trains_only_on_finished_windows():
    for s in forecast.TEST_SNAPSHOTS:
        for t in forecast._eligible(s, None):
            assert t + pd.Timedelta(days=90) <= s
