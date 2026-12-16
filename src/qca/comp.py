"""Incentive compensation plans: payout curves and a backtest of what each plan would have cost.

A plan turns quota attainment into a payout, as a multiple of the rep's on-target incentive
(OTI): payout = OTI x curve(attainment). A rep at exactly 100% earns 1.0 x OTI in every plan.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from qca.config import ASSUMPTIONS


@dataclass(frozen=True)
class Tier:
    start: float  # attainment where this tier begins (e.g. 1.0 = 100%)
    end: float    # attainment where it ends (math.inf for the last tier)
    rate: float   # payout earned per unit of attainment inside the tier


@dataclass(frozen=True)
class Plan:
    key: str
    name: str
    description: str
    tiers: tuple[Tier, ...]
    threshold: float = 0.0  # below this attainment, nothing is paid
    cap: float = math.inf   # maximum payout as a multiple of OTI
    notes: list[str] = field(default_factory=list, compare=False)

    def payout_multiple(self, attainment: float) -> float:
        if not np.isfinite(attainment) or attainment < self.threshold:
            return 0.0
        total = 0.0
        for t in self.tiers:
            if attainment > t.start:
                total += t.rate * (min(attainment, t.end) - t.start)
        return min(total, self.cap)

    def curve(self, attainment: np.ndarray) -> np.ndarray:
        return np.array([self.payout_multiple(float(a)) for a in attainment])


PLANS: dict[str, Plan] = {
    p.key: p
    for p in [
        Plan(
            "linear",
            "Linear, uncapped",
            "Paid in proportion to attainment from the first dollar; no threshold, no cap.",
            (Tier(0.0, math.inf, 1.0),),
        ),
        Plan(
            "accelerator",
            "Threshold + 2x accelerator",
            "Nothing below 50% attainment; 1x rate up to 100%; 2x rate above 100%, uncapped.",
            (Tier(0.0, 1.0, 1.0), Tier(1.0, math.inf, 2.0)),
            threshold=0.5,
        ),
        Plan(
            "capped",
            "Threshold + 1.5x accelerator + decelerator, capped at 2x",
            "Nothing below 50%; 1x up to 100%; 1.5x from 100-150%; 0.5x above 150%; payout capped at 2x OTI.",
            (Tier(0.0, 1.0, 1.0), Tier(1.0, 1.5, 1.5), Tier(1.5, math.inf, 0.5)),
            threshold=0.5,
            cap=2.0,
        ),
    ]
}


def apply_plans(bt: pd.DataFrame, oti_per_quarter: float | None = None) -> pd.DataFrame:
    """Add one payout column per plan to a quota backtest frame (quota.backtest output)."""
    oti = oti_per_quarter if oti_per_quarter is not None else ASSUMPTIONS.annual_oti / 4
    out = bt.copy()
    for key, plan in PLANS.items():
        out[f"payout_{key}"] = plan.curve(out["attainment"].to_numpy()) * oti
    out["oti"] = oti
    return out


def evaluate(paid: pd.DataFrame) -> pd.DataFrame:
    """Cost and fairness of every (quota method, plan) pair over the backtest rep-quarters."""
    rows = []
    for method, g in paid.groupby("method"):
        bookings = g["actual"].sum()
        top = g["actual"] >= g["actual"].quantile(0.8)  # top 20% by bookings
        for key, plan in PLANS.items():
            pay = g[f"payout_{key}"]
            rows.append({
                "method": method,
                "plan": key,
                "plan_name": plan.name,
                "total_payout": pay.sum(),
                "cost_of_sales": pay.sum() / bookings,
                "payout_vs_oti_budget": pay.sum() / g["oti"].sum(),
                "top20_bookings_share": g.loc[top, "actual"].sum() / bookings,
                "top20_payout_share": pay[top].sum() / pay.sum() if pay.sum() else np.nan,
                "max_single_payout_x_oti": (pay / g["oti"]).max(),
                "windfalls_over_2x": int((pay / g["oti"] > 2).sum()),
                "paid_below_50pct": int(((g["attainment"] < 0.5) & (pay > 0)).sum()),
                # Rank correlation between what a rep sold and what they were paid.
                "pay_bookings_spearman": g["actual"].corr(pay, method="spearman"),
            })
    return pd.DataFrame(rows)


def windfall_cost(paid: pd.DataFrame, plan: str) -> pd.DataFrame:
    """Payout above 2x OTI, per quota method: money paid because a quota was set too low."""
    over = (paid[f"payout_{plan}"] - 2 * paid["oti"]).clip(lower=0)
    return paid.assign(windfall=over).groupby("method")["windfall"].sum().rename(f"windfall_{plan}")
