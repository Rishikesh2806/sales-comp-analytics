"""Load raw CSVs into DuckDB, run data-quality checks, and build the cleaned star schema."""

from __future__ import annotations

from dataclasses import dataclass

import duckdb

from qca.config import AS_OF, DB_PATH, RAW_DIR, SQL_DIR


@dataclass(frozen=True)
class Check:
    name: str
    sql: str  # returns one integer: the number of affected rows
    impact: str
    action: str


# Each check runs on the RAW tables, so the counts describe the source as delivered.
CHECKS: list[Check] = [
    Check(
        "Product name not in product master",
        "SELECT count(*) FROM raw_pipeline p WHERE p.product NOT IN (SELECT product FROM raw_products)",
        "These deals get no list price, so pipeline value and price realization would be understated.",
        "Mapped 'GTXPro' to 'GTX Pro' (map_product_name).",
    ),
    Check(
        "Misspelled sector value ('technolgy')",
        "SELECT count(*) FROM raw_accounts WHERE sector = 'technolgy'",
        "Sector reports would split technology into two groups.",
        "Mapped to 'technology' (map_sector).",
    ),
    Check(
        "Misspelled country ('Philipines')",
        "SELECT count(*) FROM raw_accounts WHERE office_location = 'Philipines'",
        "Country roll-ups would not match a reference list.",
        "Mapped to 'Philippines' (map_country).",
    ),
    Check(
        "Open deal with no account",
        "SELECT count(*) FROM raw_pipeline WHERE deal_stage IN ('Prospecting','Engaging') AND (account IS NULL OR account = '')",
        "Sector and segment cannot be reported for most of the open pipeline.",
        "Kept as 'Unknown'; flagged as a CRM hygiene requirement in the BRD.",
    ),
    Check(
        "Closed deal with no account",
        "SELECT count(*) FROM raw_pipeline WHERE deal_stage IN ('Won','Lost') AND (account IS NULL OR account = '')",
        "None expected.",
        "None needed.",
    ),
    Check(
        "Deal account not in account master",
        "SELECT count(*) FROM raw_pipeline WHERE account <> '' AND account NOT IN (SELECT account FROM raw_accounts)",
        "Orphan deals would drop out of joins.",
        "None needed.",
    ),
    Check(
        "Sales rep in team list with no opportunities",
        "SELECT count(*) FROM raw_sales_teams WHERE sales_agent NOT IN (SELECT sales_agent FROM raw_pipeline)",
        "Likely new hires or inactive reps; they have no history to set a quota from.",
        "Kept in dim_rep with has_opportunities = false; excluded from quota backtests.",
    ),
    Check(
        "Won deal with zero or missing close value",
        "SELECT count(*) FROM raw_pipeline WHERE deal_stage = 'Won' AND (close_value IS NULL OR TRY_CAST(close_value AS DOUBLE) <= 0)",
        "Would understate bookings.",
        "None needed.",
    ),
    Check(
        "Lost deal recorded with close value 0",
        "SELECT count(*) FROM raw_pipeline WHERE deal_stage = 'Lost' AND TRY_CAST(close_value AS DOUBLE) = 0",
        "Lost value is invisible, so 'value lost' cannot be summed from close_value.",
        "Lost deals are valued at list price in deal_value.",
    ),
    Check(
        "Close date before engage date",
        "SELECT count(*) FROM raw_pipeline WHERE TRY_CAST(close_date AS DATE) < TRY_CAST(engage_date AS DATE)",
        "Negative sales cycles.",
        "None needed.",
    ),
    Check(
        "Prospecting deal with no engage date",
        "SELECT count(*) FROM raw_pipeline WHERE deal_stage = 'Prospecting' AND (engage_date IS NULL OR engage_date = '')",
        "Creation date unknown, so these deals cannot be placed in historical pipeline snapshots.",
        "Excluded from snapshot backtests; counted in the current pipeline only.",
    ),
    Check(
        "Duplicate opportunity_id",
        "SELECT count(*) - count(DISTINCT opportunity_id) FROM raw_pipeline",
        "Double counting.",
        "None needed.",
    ),
]


def connect(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH), read_only=read_only)


def _run_sql_file(con: duckdb.DuckDBPyConnection, name: str) -> None:
    sql = (SQL_DIR / name).read_text(encoding="utf-8")
    sql = sql.replace("{raw}", RAW_DIR.as_posix()).replace("{as_of}", AS_OF)
    con.execute(sql)


def build() -> list[dict]:
    """Build the warehouse and return the data-quality results."""
    for name in ("accounts.csv", "products.csv", "sales_pipeline.csv", "sales_teams.csv"):
        if not (RAW_DIR / name).exists():
            raise FileNotFoundError(f"{RAW_DIR / name} missing: run `uv run python scripts/download_data.py` first")
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        _run_sql_file(con, "01_staging.sql")
        results = [
            {"check": c.name, "rows": int(con.execute(c.sql).fetchone()[0]), "impact": c.impact, "action": c.action}
            for c in CHECKS
        ]
        _run_sql_file(con, "02_model.sql")
        unpriced = con.execute("SELECT count(*) FROM fact_opportunity WHERE list_price IS NULL").fetchone()[0]
        if unpriced:
            raise RuntimeError(f"{unpriced} deals still have no list price after cleaning")
    return results


def quality_report_md(results: list[dict]) -> str:
    lines = [
        "# Data quality report",
        "",
        "Generated by `qca build` from the raw CSVs. Counts are rows in the source as delivered.",
        "",
        "| Check | Rows affected | Business impact | Action taken |",
        "|---|---:|---|---|",
    ]
    for r in results:
        lines.append(f"| {r['check']} | {r['rows']:,} | {r['impact']} | {r['action']} |")
    return "\n".join(lines) + "\n"
