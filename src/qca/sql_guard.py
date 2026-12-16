"""Validate model-written SQL before it touches the warehouse.

Layers (each independent of what the model intended):
1. Parse with sqlglot (DuckDB dialect). Unparseable SQL is rejected.
2. Exactly one statement, and it must be a SELECT (or WITH ... SELECT / set operation).
3. No DDL/DML/admin node anywhere in the tree (INSERT, UPDATE, DELETE, CREATE, DROP, ALTER,
   COPY, ATTACH, PRAGMA, SET, ...), so a SELECT cannot smuggle one in.
4. Only allow-listed tables; no table functions (read_csv, glob...) and no functions that
   read files, environment variables or settings (getenv, current_setting, read_text...).
5. A row LIMIT is added when missing.
The query then runs on a read-only DuckDB connection, which is the final backstop.
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp

ALLOWED_TABLES = {"fact_opportunity", "dim_rep", "dim_account", "dim_product"}
MAX_ROWS = 200

_FORBIDDEN = tuple(
    getattr(exp, name)
    for name in ("Insert", "Update", "Delete", "Create", "Drop", "Alter", "Merge", "Copy", "Attach",
                 "Detach", "Pragma", "Set", "Command", "Use", "Transaction", "Commit", "Rollback",
                 "TruncateTable", "Grant", "Install", "LoadData", "Export")
    if hasattr(exp, name)
)


# Functions that read files, environment or settings. The read-only connection also runs
# with enable_external_access = false, so file access fails even if one slips through.
_DENY_FUNCS = {"getenv", "current_setting", "read_text", "read_blob", "glob", "query", "query_table",
               "load", "install", "checkpoint", "force_checkpoint"}
_DENY_PREFIXES = ("read_", "sniff_", "parquet_", "duckdb_", "pragma_", "iceberg_", "delta_")


class UnsafeSQL(ValueError):
    pass


def check(sql: str) -> str:
    """Return a safe, LIMITed version of sql, or raise UnsafeSQL with the reason."""
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise UnsafeSQL("empty query")
    try:
        statements = sqlglot.parse(sql, read="duckdb")
    except sqlglot.errors.ParseError as e:
        raise UnsafeSQL(f"could not parse SQL: {str(e).splitlines()[0]}") from e
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise UnsafeSQL(f"expected exactly one statement, got {len(statements)}")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise UnsafeSQL(f"only SELECT queries are allowed, got {tree.key.upper()}")
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN):
            raise UnsafeSQL(f"forbidden operation: {node.key.upper()}")
    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            # e.g. FROM read_csv('...') parses as a Table wrapping a function call
            raise UnsafeSQL("table functions are not allowed")
        name = table.name.lower()
        if table.args.get("db") or table.args.get("catalog"):
            raise UnsafeSQL(f"schema-qualified table not allowed: {table.sql()}")
        if name not in ALLOWED_TABLES and name not in cte_names:
            raise UnsafeSQL(f"table not allowed: {name}")
    for fn in tree.find_all(exp.Func):
        fname = (fn.name if isinstance(fn, exp.Anonymous) else fn.sql_name()).lower()
        if fname in _DENY_FUNCS or fname.startswith(_DENY_PREFIXES):
            raise UnsafeSQL(f"function not allowed: {fname}")
    if isinstance(tree, exp.Select) and not tree.args.get("limit"):
        tree = tree.limit(MAX_ROWS)
    return tree.sql(dialect="duckdb")
