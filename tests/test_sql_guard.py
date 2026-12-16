import pytest

from qca.sql_guard import UnsafeSQL, check

SAFE = [
    "SELECT rep, sum(close_value) FROM fact_opportunity WHERE is_won GROUP BY 1",
    "WITH w AS (SELECT * FROM fact_opportunity WHERE is_won) SELECT count(*) FROM w",
    "SELECT r.region, count(*) FROM fact_opportunity f JOIN dim_rep r USING (rep) GROUP BY 1",
    "SELECT median(cycle_days), quantile_cont(close_value, 0.9) FROM fact_opportunity",
]
UNSAFE = [
    "DROP TABLE dim_rep",
    "DELETE FROM fact_opportunity",
    "UPDATE fact_opportunity SET close_value = 0",
    "INSERT INTO dim_rep SELECT * FROM dim_rep",
    "SELECT 1; DROP TABLE dim_rep",
    "CREATE TABLE x AS SELECT 1",
    "COPY fact_opportunity TO 'out.csv'",
    "ATTACH 'other.db'",
    "PRAGMA database_list",
    "SET enable_external_access = true",
    "SELECT * FROM read_csv('data/raw/sales_pipeline.csv')",
    "SELECT * FROM 'data/raw/accounts.csv'",
    "SELECT * FROM glob('*')",
    "SELECT * FROM raw_pipeline",
    "SELECT * FROM main.fact_opportunity",
    "SELECT getenv('GEMINI_API_KEY')",
    "SELECT current_setting('home_directory')",
    "SELECT read_text('.env')",
    "SELECT * FROM duckdb_settings()",
    "",
    "this is not sql",
]


@pytest.mark.parametrize("sql", SAFE)
def test_safe_queries_pass(sql):
    assert check(sql)


@pytest.mark.parametrize("sql", UNSAFE)
def test_unsafe_queries_are_rejected(sql):
    with pytest.raises(UnsafeSQL):
        check(sql)


def test_limit_is_added_when_missing():
    assert "LIMIT 200" in check("SELECT * FROM dim_rep")
    assert "LIMIT 5" in check("SELECT * FROM dim_rep LIMIT 5")


def test_readonly_connection_blocks_writes_and_files(con):
    # Run in a fresh process: DuckDB refuses a second connection to the same file with a
    # different config inside one process, and the session fixture already holds one.
    import subprocess
    import sys
    code = (
        "from qca.assistant import readonly_connection\n"
        "c = readonly_connection()\n"
        "for q in ['DELETE FROM fact_opportunity', \"SELECT * FROM read_csv('data/raw/accounts.csv')\"]:\n"
        "    try:\n"
        "        c.execute(q); print('ALLOWED', q)\n"
        "    except Exception:\n"
        "        print('BLOCKED')\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.stdout.split() == ["BLOCKED", "BLOCKED"], out.stdout + out.stderr
