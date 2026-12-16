"""GenAI analyst: ask a business question in English, get an answer backed by SQL.

Flow: question -> Gemini writes one DuckDB SELECT (structured JSON output) -> sql_guard
validates it -> it runs on a read-only, no-file-access connection -> if the guard or the
database rejects it, the error goes back to the model for one repair attempt -> Gemini
writes a short answer using only the numbers in the result. The SQL is always shown, so
a human can check how the number was produced.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

import duckdb
import pandas as pd
from dotenv import load_dotenv
from pydantic import BaseModel

from qca.config import DB_PATH, ROOT
from qca.sql_guard import UnsafeSQL, check

SCHEMA = """
Tables (DuckDB). One row per opportunity in fact_opportunity; data covers Oct 2016 - Dec 2017.

fact_opportunity(
  opportunity_id VARCHAR, rep VARCHAR, product VARCHAR, account VARCHAR NULL (often NULL for open deals),
  deal_stage VARCHAR  -- one of 'Prospecting','Engaging','Won','Lost'
  engage_date DATE NULL, close_date DATE NULL (NULL while open),
  close_value DOUBLE NULL (booked revenue; only meaningful for Won; Lost deals have 0),
  series VARCHAR, list_price DOUBLE,
  is_closed BOOLEAN, is_won BOOLEAN,
  deal_value DOUBLE        -- close_value for Won, list_price otherwise
  price_realization DOUBLE -- close_value / list_price, Won only
  cycle_days INTEGER       -- close_date - engage_date, closed deals only
  open_age_days INTEGER    -- days in Engaging as of 2017-12-31, Engaging only
  close_quarter VARCHAR    -- e.g. '2017-Q3', closed deals only
)
dim_rep(rep VARCHAR, manager VARCHAR, region VARCHAR  -- 'Central','East','West'
        , has_opportunities BOOLEAN)
dim_account(account VARCHAR, sector VARCHAR, year_established INTEGER, revenue_musd DOUBLE,
            employees INTEGER, office_location VARCHAR, subsidiary_of VARCHAR NULL,
            segment VARCHAR  -- 'Enterprise' (revenue >= 5000), 'Mid-market' (>= 1000), 'SMB'
)
dim_product(product VARCHAR, series VARCHAR, list_price DOUBLE)
Join keys: fact_opportunity.rep = dim_rep.rep; fact_opportunity.account = dim_account.account;
fact_opportunity.product = dim_product.product.
"""

SQL_SYSTEM = f"""You are a sales operations analyst who writes DuckDB SQL.
Write exactly ONE read-only SELECT statement that answers the question using only these tables:
{SCHEMA}
Definitions the business uses:
- bookings / revenue = SUM(close_value) over Won deals.
- win rate = won deals / (won + lost deals); open deals are excluded.
- average deal size = AVG(close_value) over Won deals.
- sales cycle = cycle_days of Won deals unless the question says otherwise.
- "pipeline" = open deals (Prospecting or Engaging), valued at deal_value.
Rules: no DDL/DML, no file or table functions, no comments. Give columns clear aliases.
Round money to 0 decimals and rates to 4 decimals. If the question cannot be answered from
these tables, return sql = "" and say why in explanation."""

ANSWER_SYSTEM = """You turn a SQL result into a short answer for a sales leader.
Use ONLY numbers that appear in the result table; never estimate or invent figures.
Format money like $1.23M or $45,600 and rates as percentages. 1-3 sentences.
If the result is empty, say that no matching data was found."""


class SQLDraft(BaseModel):
    sql: str
    explanation: str


@dataclass
class Answer:
    question: str
    sql: str = ""
    result: pd.DataFrame | None = None
    answer: str = ""
    error: str = ""
    attempts: list[dict] = field(default_factory=list)
    model_calls: int = 0


def _client():
    load_dotenv(ROOT / ".env")
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError("Set GEMINI_API_KEY in .env (free key: https://aistudio.google.com)")
    from google import genai
    return genai.Client(api_key=key)


def _model() -> str:
    load_dotenv(ROOT / ".env")
    return os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")


def readonly_connection() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": False})


def _generate(client, contents: str, system: str, schema=None, retries: int = 4):
    from google.genai import errors, types
    cfg = types.GenerateContentConfig(system_instruction=system, temperature=0,
                                      response_mime_type="application/json" if schema else "text/plain",
                                      response_schema=schema)
    delay = 10.0
    for attempt in range(retries + 1):
        try:
            return client.models.generate_content(model=_model(), contents=contents, config=cfg)
        except errors.APIError as e:  # free tier: back off on 429 / transient 5xx
            if attempt == retries or getattr(e, "code", None) not in (429, 500, 502, 503, 504):
                raise
            time.sleep(delay)
            delay *= 2


def write_sql(question: str, client=None, con=None, max_repairs: int = 1) -> Answer:
    """Generate, guard and run SQL. One repair round if the guard or DuckDB rejects it."""
    client = client or _client()
    own = con is None
    con = con or readonly_connection()
    ans = Answer(question=question)
    prompt = f"Question: {question}"
    try:
        for _ in range(max_repairs + 1):
            resp = _generate(client, prompt, SQL_SYSTEM, SQLDraft)
            ans.model_calls += 1
            draft: SQLDraft = resp.parsed
            if draft is None or not draft.sql.strip():
                ans.error = f"model declined: {draft.explanation if draft else 'no output'}"
                ans.attempts.append({"sql": "", "error": ans.error})
                return ans
            try:
                safe = check(draft.sql)
                df = con.execute(safe).df()
                ans.sql, ans.result, ans.error = safe, df, ""
                ans.attempts.append({"sql": safe, "error": ""})
                return ans
            except (UnsafeSQL, duckdb.Error) as e:
                ans.error = f"{type(e).__name__}: {str(e).splitlines()[0]}"
                ans.attempts.append({"sql": draft.sql, "error": ans.error})
                prompt = (f"Question: {question}\nYour previous SQL was rejected.\nSQL: {draft.sql}\n"
                          f"Error: {ans.error}\nWrite a corrected query.")
        return ans
    finally:
        if own:
            con.close()


def ask(question: str) -> Answer:
    client = _client()
    ans = write_sql(question, client)
    if ans.result is None:
        ans.answer = f"Could not answer: {ans.error}"
        return ans
    table = ans.result.head(50).to_csv(index=False)
    resp = _generate(client, f"Question: {question}\nSQL used:\n{ans.sql}\nResult (CSV):\n{table}", ANSWER_SYSTEM)
    ans.model_calls += 1
    ans.answer = (resp.text or "").strip()
    return ans


def format_answer(ans: Answer) -> str:
    parts = [ans.answer, "", "SQL:", ans.sql or "(none)"]
    if ans.result is not None:
        parts += ["", ans.result.head(20).to_string(index=False)]
    if len(ans.attempts) > 1:
        parts += ["", f"(repaired after: {ans.attempts[0]['error']})"]
    return "\n".join(parts)
