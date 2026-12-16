import duckdb
import pytest

from qca.config import DB_PATH


@pytest.fixture(scope="session")
def con():
    if not DB_PATH.exists():
        pytest.skip("warehouse not built: run `uv run qca build`")
    c = duckdb.connect(str(DB_PATH), read_only=True)
    yield c
    c.close()


@pytest.fixture
def mem_copy(con):
    """A writable in-memory copy of the cleaned tables, for what-if tests."""
    m = duckdb.connect()
    for t in ("fact_opportunity", "dim_rep", "dim_account", "dim_product"):
        m.register(f"_{t}", con.execute(f"SELECT * FROM {t}").df())
        m.execute(f"CREATE TABLE {t} AS SELECT * FROM _{t}")
    yield m
    m.close()
