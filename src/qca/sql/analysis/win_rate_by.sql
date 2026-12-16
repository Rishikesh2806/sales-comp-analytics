-- {dim} is substituted by the caller from a fixed allowlist (see pipeline.py).
SELECT
    COALESCE(CAST({dim} AS VARCHAR), 'Unknown')   AS segment,
    count(*) FILTER (WHERE is_won)                AS won,
    count(*) FILTER (WHERE deal_stage = 'Lost')   AS lost,
    sum(close_value) FILTER (WHERE is_won)        AS bookings
FROM fact_opportunity
LEFT JOIN dim_account USING (account)
LEFT JOIN dim_rep USING (rep)
WHERE is_closed
GROUP BY 1
ORDER BY bookings DESC;
