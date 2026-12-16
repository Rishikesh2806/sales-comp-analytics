"""Paths and business assumptions.

Every number that is an assumption (not something measured from the data) lives here,
so a reviewer can see and change it in one place. docs/BRD.md explains each one.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw"
DB_PATH = ROOT / "data" / "warehouse.duckdb"
OUT_DIR = ROOT / "outputs"
SQL_DIR = Path(__file__).resolve().parent / "sql"

DATASET_URL = (
    "https://maven-datasets.s3.amazonaws.com/CRM+Sales+Opportunities/"
    "CRM+Sales+Opportunities.zip"
)
# sha256 of the CSVs we analysed; the download script refuses anything else,
# so every number in the docs is reproducible from exactly this data.
RAW_SHA256 = {
    "accounts.csv": "e5242324768a563fc632cddfed49a29acbbf2892b8a3c6453cc9650de9ae0358",
    "products.csv": "7c1c8cbbdb6d4c286902e1985eeb529a36366d6a43f43cd4a93c4b1da2a6eb84",
    "sales_pipeline.csv": "825ce8f6c32d4009548b468df3173d55a46fd73f2531f532c5459371dc52adf2",
    "sales_teams.csv": "aeff1272ebe196f5a27e3fc0578aa27abf48ed9ae461aa344fb95990e5ad8bd1",
}

# The dataset ends here: anything still open on this date is "current pipeline".
AS_OF = "2017-12-31"

SEED = 2027


@dataclass(frozen=True)
class Assumptions:
    # Assumed annual on-target incentive per rep (USD). Not in the data.
    annual_oti: float = 20_000.0
    # Team quota = prior quarter team bookings x (1 + stretch). A common planning convention.
    quota_stretch: float = 0.05
    # Forecast horizon for "will this open deal be won", in days (one quarter).
    horizon_days: int = 90
    # Monte Carlo draws for the next-quarter bookings / comp-cost simulation.
    mc_draws: int = 20_000


ASSUMPTIONS = Assumptions()
