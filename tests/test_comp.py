import math

import numpy as np
import pandas as pd
import pytest

from qca import comp

LIN, ACC, CAP = comp.PLANS["linear"], comp.PLANS["accelerator"], comp.PLANS["capped"]


@pytest.mark.parametrize("plan", [LIN, ACC, CAP])
def test_every_plan_pays_one_oti_at_quota(plan):
    assert plan.payout_multiple(1.0) == pytest.approx(1.0)


def test_threshold_is_a_cliff():
    assert ACC.payout_multiple(0.4999) == 0
    assert ACC.payout_multiple(0.5) == pytest.approx(0.5)
    assert LIN.payout_multiple(0.3) == pytest.approx(0.3)


def test_accelerator_rate_above_quota():
    assert ACC.payout_multiple(1.5) == pytest.approx(1.0 + 2 * 0.5)
    assert ACC.payout_multiple(3.0) == pytest.approx(5.0)  # uncapped


def test_capped_plan_tiers_and_cap():
    assert CAP.payout_multiple(1.5) == pytest.approx(1.0 + 1.5 * 0.5)       # 1.75
    assert CAP.payout_multiple(2.0) == pytest.approx(1.75 + 0.5 * 0.5)      # 2.0
    assert CAP.payout_multiple(4.0) == pytest.approx(2.0)                   # capped


@pytest.mark.parametrize("plan", [LIN, ACC, CAP])
def test_payout_never_decreases_with_attainment(plan):
    y = plan.curve(np.linspace(0, 4, 401))
    assert np.all(np.diff(y) >= -1e-12)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -1.0])
def test_bad_attainment_pays_nothing_or_is_safe(bad):
    assert CAP.payout_multiple(bad) == 0.0


def test_apply_plans_uses_quarterly_oti():
    bt = pd.DataFrame({"quarter": ["q"], "rep": ["a"], "region": ["r"], "method": ["m"],
                       "quota": [100.0], "actual": [100.0], "attainment": [1.0], "team_target": [100.0]})
    out = comp.apply_plans(bt, oti_per_quarter=5000)
    assert out["payout_linear"].iloc[0] == pytest.approx(5000)
    assert out["payout_capped"].iloc[0] == pytest.approx(5000)
